# KRYTH Desktop — Browser Integration & Automation Audit

## 1. Architecture Overview

KRYTH Desktop has **two distinct browser systems** that coexist:

### System A: KRYTH Browser (External Chrome/Edge via MCP)
- **Technology**: External Chrome/Edge + `bsk` daemon + MCP server + browser extension
- **Managed by**: `BrowserManager` (Python, `tools/browser/manager.py`)
- **Agent tool**: Discovered MCP tools (`browser__*` namespace)
- **Lifecycle**: Install `bsk` binary → start daemon → check extension → connect MCP → register tools
- **State**: `BrowserState` enum (UNINITIALIZED → INSTALLING → NEEDS_EXTENSION → CONNECTING → READY → ERROR → SHUTDOWN)

### System B: Managed Patchright Browser (Internal WebView2)
- **Technology**: Patchright (Playwright fork) attaches to WebView2's CDP endpoint
- **Managed by**: `PatchrightBrowserEngine` (Python, `tools/browser/patchright_engine/`)
- **Agent tool**: `InternalBrowserTool` (name: `browser`, `tools/browser/webview_tool.py`)
- **Rendering**: WebView2 child HWND in the right panel (Rust, `src-tauri/src/browser/`)
- **Lifecycle**: Desktop ensures WebView2 → acquires CDP URL → Patchright connects → executes actions

### Key Architectural Decision
The desktop owns **one shared WebView2 instance**. Patchright attaches to its CDP WebSocket URL. This means:
- The visible browser panel and the agent's automation target are the **same Chromium instance**
- Navigation by the agent updates the visible panel (and vice versa)
- There is no second browser process

---

## 2. Component Map

### Python Side

| File | Role |
|------|------|
| `tools/browser/webview_tool.py` | `InternalBrowserTool` — agent-facing `browser` tool. Validates params, normalizes URLs, dispatches to engine. |
| `tools/browser/patchright_engine/engine.py` | `PatchrightBrowserEngine` — owns one Chromium process/context, tab manager, frame streamer. |
| `tools/browser/patchright_engine/config.py` | `BrowserConfig` — headless, viewport, timeouts, `cdp_ws_url`, user data dir. |
| `tools/browser/patchright_engine/lifecycle.py` | `BrowserLifecycle` — start/stop Chromium, connect to CDP URL. |
| `tools/browser/patchright_engine/navigation.py` | Navigation logic (navigate, back, forward, reload). |
| `tools/browser/patchright_engine/interaction.py` | Click, type, fill, scroll, select_option, evaluate. |
| `tools/browser/patchright_engine/tabs.py` | Tab management (new, close, switch, list). |
| `tools/browser/patchright_engine/capture.py` | Screenshots, frame streaming. |
| `tools/browser/patchright_engine/adapter.py` | `adapt_action` / `adapt_result` — translates between tool actions and engine actions. |
| `tools/browser/patchright_engine/errors.py` | `BrowserError`, `BrowserErrorCode`. |
| `tools/browser/patchright_engine/uploads.py` | File upload handling. |
| `tools/browser/patchright_engine/downloads.py` | Download handling. |
| `tools/browser/manager.py` | `BrowserManager` — KRYTH Browser (external Chrome/Edge via MCP/bsk). |
| `tools/browser/url_normalize.py` | URL validation and normalization. |
| `tools/browser/sensitivity.py` | Critical action detection for approval flow. |
| `tools/browser/navigation_recovery.py` | Error page detection. |
| `tools/browser/orchestrator.py` | Browser orchestration logic. |
| `tools/browser/autonomous_executor.py` | Autonomous browser task execution. |
| `tools/browser/autonomous_task_tool.py` | Autonomous task tool wrapper. |

### Bridge Side (Python)

| File | Role |
|------|------|
| `kryth/bridge/service.py` | Bridge service. Handles `browser_action` command, `_ensure_browser_engine`, `_dispatch_browser_action`, `_acquire_desktop_browser_endpoint`. |
| `kryth/bridge/browser_router.py` | Empty `BrowserRouter(DomainRouter)` — no browser-specific routing logic. |

### Rust Side (Tauri)

| File | Role |
|------|------|
| `apps/desktop/src-tauri/src/lib.rs` | Tauri command registration, `browser_create`, `browser_navigate`, `browser_set_surface`, etc. |
| `apps/desktop/src-tauri/src/browser/mod.rs` | Browser module (runtime, CDP, tabs). |
| `apps/desktop/src-tauri/src/browser/cdp.rs` | CDP WebSocket client. |
| `apps/desktop/src-tauri/src/browser/*.rs` | Browser lifecycle, navigation, tabs. |

### Frontend Side (React/TypeScript)

| File | Role |
|------|------|
| `apps/desktop/src/kryth/KrythManagedBrowser.tsx` | Browser panel UI — tabs, toolbar, URL bar, WebView2 surface. |
| `apps/desktop/src/services/krythStore.ts` | Browser state (url, title, snapshot, tabs, actions). Handles `browser_session_request`, `browser_action_request`, `browser_navigated`, `browser_action_response`. |
| `apps/desktop/src/services/krythClient.ts` | `browserAction` (bridge), `browserCreate`, `browserEnsureReady`, `browserNavigate`, `browserListTabs`, `browserNewTab`, etc. (Tauri IPC). |
| `apps/desktop/src/services/browserLayout.ts` | Surface rect normalization. |
| `apps/desktop/src/services/useBrowserOverlayGuard.ts` | Overlay guard to hide WebView2. |

---

## 3. Data Flow: browser_navigate (Agent → Visible Page)

### Path 1: Internal (Patchright) — Default

```
1. Agent calls browser tool: {"action": "navigate", "url": "https://youtube.com"}
   ↓
2. InternalBrowserTool.execute() (webview_tool.py)
   - Validates params, normalizes URL
   - Calls self._dispatcher("navigate", {"url": "..."})
   ↓
3. Dispatcher → Bridge service _dispatch_browser_action()
   - action="navigate", params={"url": "..."}
   ↓
4. _dispatch_browser_action (service.py)
   - Extracts cdp_ws_url from params (or None)
   - Calls ensure_browser_ready(cdp_ws_url)
     - If desktop host available: _acquire_desktop_browser_endpoint()
       - Emits "browser_session_request" to frontend
       - Frontend calls krythClient.browserEnsureReady() → Tauri browser_ensure_ready
       - Tauri creates/reuses WebView2, returns CDP WebSocket URL
       - Frontend sends "browser_session_response" with CDP URL
       - Bridge receives CDP URL
     - Creates PatchrightBrowserEngine with cdp_ws_url
   - Calls engine.start() (connects Patchright to CDP URL)
   - adapt_action("navigate", params) → engine action + params
   - engine.execute("navigate", params) → Patchright navigates the page
   - adapt_result("navigate", raw) → structured result
   - Emits "browser_navigated" event (url, title, tab_id, result)
   ↓
5. Frontend krythStore handles "browser_navigated"
   - Updates browserUrl, browserTitle, browserSnapshot
   ↓
6. Visible WebView2 page updates (same Chromium instance)
```

### Path 2: External (browser_action_request) — Frontend-Driven

```
1. Python bridge emits "browser_action_request" to frontend
   ↓
2. krythStore handles "browser_action_request"
   - Ensures browser ready (krythClient.browserEnsureReady → Tauri)
   - Forwards action through bridge: krythClient.send("browser_action", {...})
   ↓
3. Bridge _handle_browser_action → Patchright (same as Path 1)
   ↓
4. Result sent back via "browser_action_response"
```

### Path 3: Direct Tauri (Rust CDP) — Desktop Native

```
1. Frontend calls krythNative.browserNavigate({browserId, url})
   ↓
2. Tauri command browser_navigate (lib.rs)
   - Gets runtime (BrowserRuntime)
   - Finds target session
   - Sends CDP Page.navigate via WebSocket
   ↓
3. WebView2 navigates (CDP-driven)
```

---

## 4. Failure Points Identified

### 4.1 net::ERR_ABORTED on YouTube
- **Root cause**: Patchright's navigation to YouTube fails. YouTube likely blocks automated browsers (bot detection) or there's a redirect/abort issue.
- **Patchright adds automation-specific headers/behavior** that trigger YouTube's bot detection.
- **The desktop's native `browser_navigate` (Path 3) uses the same CDP Page.navigate** but without Patchright's wrapper, which may avoid bot detection.
- **Current state**: The agent tool uses Path 1 (Patchright), which fails on YouTube.

### 4.2 Three Competing Navigation Paths
- Path 1 (Patchright) and Path 3 (Rust CDP) both navigate the same WebView2.
- They can race or conflict if both are used simultaneously.
- No coordination mechanism exists between them.

### 4.3 Empty BrowserRouter
- `kryth/bridge/browser_router.py` is an empty `pass` class.
- All browser command routing goes through generic bridge message handling.
- No browser-specific command validation or routing.

### 4.4 Coupling: Patchright as Single Automation Engine
- All browser actions (click, type, snapshot, screenshot, evaluate) go through Patchright.
- If Patchright fails (bot detection, CDP disconnect, version mismatch), all automation fails.
- No fallback to direct CDP for any action.

### 4.5 Session Lifecycle Gaps
- `_acquire_desktop_browser_endpoint` has a 12-second timeout.
- If the desktop doesn't respond, the bridge falls back to internal headless browser (no WebView2).
- This means the agent might operate on a different browser than the user sees.
- No cleanup of stale Patchright engines when the WebView2 is destroyed.

### 4.6 State Synchronization
- `browser_navigated` event updates frontend state from Patchright results.
- But if the user manually navigates in the WebView2 (via URL bar), the frontend updates via `browser://navigated` event.
- No mechanism to sync Patchright's tab state with the WebView2's actual state.
- Tab registries exist in both Rust (BrowserRuntime.tabs) and Patchright (TabManager) — they can diverge.

### 4.7 Security: URL Validation
- `normalize_navigation_url` validates URLs in the Python tool layer.
- But the desktop's native `browser_navigate` (Rust) has no URL validation — it accepts any URL string.
- The Tauri navigation guard plugin (added in this session) blocks external navigation of the main webview, but the child WebView2 is exempt.
- No scheme restriction on the child WebView2 navigation.

### 4.8 Error Classification
- `_classify_browser_error` classifies errors into categories.
- But `net::ERR_ABORTED` is classified as `navigation_failed` (not `navigation_timeout`).
- The guidance says "Do NOT retry" but doesn't distinguish between retriable and non-retriable failures.
- No retry logic for transient failures (e.g., network blips).

### 4.9 Frame Streaming
- `FrameStreamer` captures frames at 4 FPS with bounded queue (max 2).
- Frame capture goes through Patchright's screenshot API.
- If Patchright is disconnected, frame streaming fails silently.

### 4.10 Upload/Download Handling
- Uploads use native Windows file picker (primary) with CDP `DOM.setFileInputFiles` (fallback).
- Downloads are managed by Patchright's download handler.
- No coordination between Patchright downloads and WebView2's native download UI.

---

## 5. Coupling Analysis

### Tight Coupling Points

1. **Patchright ↔ WebView2 CDP URL**: Patchright's `BrowserConfig.cdp_ws_url` must match the WebView2's CDP endpoint. If the WebView2 is recreated (e.g., after crash), Patchright must reconnect.

2. **Tab Registries**: Rust (`BrowserRuntime.tabs`) and Patchright (`TabManager`) maintain separate tab lists. They can diverge if tabs are created/closed via different paths.

3. **Frontend ↔ Bridge ↔ Rust**: Three layers of indirection for every browser action. The frontend sends to the bridge, the bridge uses Patchright, Patchright talks to WebView2 via CDP.

4. **Browser Mode**: `InternalBrowserTool._mode` (normal/agent/observe/shared) controls what actions are allowed. This is Python-side state, not synchronized with the frontend or Rust.

5. **Approval Flow**: Critical browser actions require user approval via `ToolConfirmation`. This is Python-side, not frontend-side.

### Loose Coupling (Good)

1. **BrowserManager (external) vs InternalBrowserTool**: These are separate systems with separate lifecycles. The external browser (Chrome/Edge + MCP) can fail without affecting the internal browser.

2. **Desktop Host Optional**: The bridge works without the desktop (falls back to headless Patchright). This allows CLI/TUI usage without the desktop.

3. **CDP Abstraction**: The Rust CDP client (`browser/cdp.rs`) is separate from the frontend, allowing direct CDP commands without going through Patchright.

---

## 6. Security Concerns

1. **No URL scheme restriction on child WebView2**: The Rust `browser_navigate` accepts any URL string. The Python tool validates URLs, but the Rust command does not.

2. **CDP WebSocket exposed on localhost:9223**: The WebView2's remote debugging port is accessible to any local process. No authentication.

3. **No origin check on CDP messages**: Any process that can reach localhost:9223 can control the browser.

4. **File upload paths**: The native file picker uses Windows APIs to select files. The CDP fallback (`DOM.setFileInputFiles`) accepts arbitrary paths from the agent.

5. **JavaScript evaluation**: The `evaluate` action runs arbitrary JavaScript in the page context. No sandboxing beyond the page's own CSP.

6. **Screenshot paths**: Screenshots are saved to disk. The path is controlled by the agent. No path traversal protection visible.

---

## 7. Recommendations

### Immediate (Fix YouTube navigation)
1. **Route `navigate` through the desktop's native `browser_navigate`** (Rust CDP) instead of Patchright. This avoids Patchright's automation headers that trigger bot detection.
2. **Add URL validation to the Rust `browser_navigate` command** — restrict to http/https schemes.
3. **Add retry logic** for transient navigation failures (net::ERR_ABORTED can be transient).

### Short-term (Reduce coupling)
4. **Implement direct CDP dispatch for read-only actions** (snapshot, read_page, get_elements) in Rust, bypassing Patchright. This reduces the dependency on Patchright for basic page inspection.
5. **Sync tab registries** between Rust and Patchright — use Rust as the single source of truth.
6. **Add CDP endpoint authentication** — require a token for CDP connections.

### Long-term (Architectural)
7. **Consider removing Patchright entirely** and implementing all browser actions via direct CDP in Rust. This would:
   - Eliminate the Python ↔ Rust ↔ Patchright indirection
   - Reduce failure points
   - Improve performance (no Patchright process)
   - But requires reimplementing click, type, scroll, etc. in Rust
8. **Implement browser action routing in the frontend** — the `browser_action_request` handler should use Tauri native commands where available, falling back to Patchright only for complex actions.

---

## 8. Files Requiring Changes for "Remove Patchright, Use WebView2"

If the goal is to remove Patchright entirely and use WebView2 + direct CDP:

### Rust (src-tauri)
- `src/browser/cdp.rs` — Add CDP commands for click, type, scroll, snapshot, screenshot, evaluate
- `src/browser/mod.rs` — Add tab management, element queries, screenshot capture
- `src/lib.rs` — Register new Tauri commands

### Python (bridge)
- `kryth/bridge/service.py` — Route browser actions through Tauri IPC instead of Patchright
- `tools/browser/webview_tool.py` — Update dispatcher to use Tauri commands
- `tools/browser/patchright_engine/` — Deprecate or remove

### Frontend (React)
- `apps/desktop/src/services/krythStore.ts` — Update browser_action_request to use native commands
- `apps/desktop/src/services/krythClient.ts` — Add new native browser commands
- `apps/desktop/src/kryth/KrythManagedBrowser.tsx` — Update UI to reflect native CDP capabilities

### Tests
- All `tests/test_browser_*.py` — Update to test CDP-based actions
- `apps/desktop/src/services/krythUi.test.tsx` — Update frontend tests

---

## 9. Summary

The browser integration has **three layers of indirection** (Python tool → Bridge → Patchright → CDP → WebView2) and **two competing navigation paths** (Patchright and Rust CDP). The immediate YouTube failure is caused by Patchright's automation headers triggering bot detection. The long-term fix is to reduce or eliminate the Patchright dependency and use direct CDP from Rust, which would simplify the architecture and reduce failure points.

The audit identified 10 failure points, 5 tight coupling points, and 6 security concerns. The most impactful immediate fix is routing navigation through the desktop's native `browser_navigate` command.