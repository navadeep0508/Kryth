# KRYTH Desktop — System Architecture

## 1. Three-Layer Architecture
```
+-------------------------------------------------------------------+
| React + TypeScript Frontend (apps/desktop/src)                    |
| - Zustand stores: bridgeStore, workspaceStore                     |
| - Views: IconRail, Sidebar, WelcomeView, SplashScreen,            |
|   ConversationPanel, RightWorkspacePane, SetupWizard, Settings    |
+---------------------------------+---------------------------------+
                                  | Tauri IPC + Event Channel
+---------------------------------v---------------------------------+
| Rust / Tauri 2 Shell (apps/desktop/src-tauri/src)                 |
| - sidecar/mod.rs: SidecarManager, health polling, discovery       |
| - bridge/mod.rs: authenticated WebSocket transport (Header token) |
| - workspace/mod.rs: path-jailed file CRUD, search, skill scanner  |
| - git/mod.rs: status, diff, stage, unstage, commit                |
| - browser/mod.rs, browser/cdp.rs, browser/embed.rs: shared Edge   |
+---------------------------------+---------------------------------+
                                  | Localhost WebSocket (Bearer)
+---------------------------------v---------------------------------+
| Python Agent Engine Sidecar (kryth/bridge/)                       |
| - Standalone PyInstaller binary in release builds                 |
| - Agent loop, LLM streaming, tool execution, approval authority,  |
|   session SQLite persistence, checkpoints, MCP, diagnostics       |
+-------------------------------------------------------------------+
```

## 2. Security Boundaries
- **Python owns intelligence and approval enforcement** (`APPROVAL_BACKEND_ONLY`).
- **Rust owns native boundaries and process supervision** (`TAURI_DENY_BY_DEFAULT`, `NO_ORPHAN_PROCESSES`, path-jailed workspace I/O).
- **React renders state and requests typed Tauri commands** — service tokens and API keys are never exposed in frontend state or logs (`CREDENTIALS_NEVER_LOGGED`).

## 3. Browser Subsystem — Native Embed + Shared Instance

KRYTH's in-panel browser is a real, shell-owned Microsoft Edge (Chromium)
instance. It is not an iframe, not a screenshot stream, and not a second
Playwright browser. The user and the agent operate on the same native window,
the same tabs, the same cookies and the same DOM.

### 3.1 Components

| File | Responsibility |
|------|----------------|
| `src/browser/mod.rs` | Shared runtime (`BrowserRuntime`), tab registry, CDP event pump (`target/*`, `page/*`), `browser://tabs` / `browser://navigated` / `browser://loaded` events |
| `src/browser/cdp.rs` | One persistent flattened CDP WebSocket client (split sink/reader, per-command oneshot routing, 30s timeout) |
| `src/browser/embed.rs` | Win32 embedding: `find_main_window`, `create_container`, `embed_browser` (`SetParent`), viewport calibration (`measure_viewport_fit`, `fit_client_bounds`, `set_browser_bounds`) |
| `src/lib.rs` | `browser_*` Tauri commands, `launch_edge_with_cdp`, kill-on-close Job Object, process-tree discovery, launch-failure cleanup guard, surface calibration loop |
| `src/browser/poc.rs` | Ignored integration PoC proving embedding + viewport fit + bidirectional shared CDP |
| `src/kryth/KrythManagedBrowser.tsx` | Right-panel toolbar/tab UI, surface reporting (`ResizeObserver` + visibility), hides the native child on unmount |
| `kryth/bridge/service.py` | `_ensure_browser_engine(cdp_ws_url)` — one Patchright engine that attaches to the shell's Edge over CDP, recreating when the endpoint changes |
| `tools/browser/patchright_engine/` | `BrowserLifecycle` (`connect_over_cdp`), `TabManager` (adopts shell pages with CDP target ids), interaction/capture/navigation modules |

### 3.2 Lifecycle and Ownership

1. **Launch (Rust).** `browser_create` serializes creation with
   `browser_create_lock`. It reuses a live runtime only when the CDP socket is
   connected **and** `Target.getTargets` still reports a `page` target; a dead
   browser or a browser whose last tab was closed is torn down and relaunched.
   Edge starts offscreen (`--window-position=-32000,-32000`) with an isolated
   per-launch `--user-data-dir` and `--remote-debugging-port` (preferred 9222,
   ephemeral if busy). The launched process tree is placed in a Job Object with
   `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
2. **Cleanup on failure.** `EdgeLaunchGuard` wraps the launch result. Any
   failure before the runtime takes ownership (CDP connect, auto-attach, target
   discovery, window discovery) drops the guard, which closes the job handle
   (killing the whole Edge tree) and removes the temporary profile — no orphan
   processes.
3. **CDP attachment (Rust).** `CdpConnection::connect` opens the browser-level
   WebSocket from `/json/version`. `Target.setAutoAttach` (flatten) plus an
   explicit `Target.attachToTarget` pass adopt existing pages, enabling
   `Page.enable`. `Target.attachedToTarget` / `targetInfoChanged` /
   `targetDestroyed` / `detachedFromTarget` keep the Rust tab registry and the
   emitted UI events in sync. `detachedFromTarget` resolves the target from the
   session id when CDP omits `targetId`.
4. **Native embedding (Rust).** The React surface reports its CSS-pixel
   rectangle (relative to the WebView viewport) through `browser_set_surface`.
   Rust multiplies it by the window DPI factor and uses the result directly as
   **parent-client** coordinates; adding the window's screen origin here would
   double-count the window position and shift the surface off the panel.
   Surface work is serialized by `browser_surface_lock` (React can report from
   its start effect, a `ResizeObserver` and a visibility change at once) and
   runs on Tauri's UI thread through `run_on_main_thread`: create the `STATIC`
   child container, re-parent the Edge top-level `Chrome_WidgetWin_1` window
   with `SetParent`, resize it, and show/hide it. The UI thread owns the
   container and pumps window messages, which cross-process Chromium children
   require; calling `ShowWindow` from a tokio worker deadlocks. Edge's own
   caption/thick frame/popup styles are stripped and replaced with
   `WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN | WS_CLIPSIBLINGS`. Success is
   checked with `GetAncestor(GA_PARENT)`, not `GetParent`/`IsChild` (which
   depend on the `WS_CHILD` style being set first). `raise_container` /
   `raise_browser` pass `HWND_TOP` = `(HWND)0`; `(HWND)-1` is `HWND_TOPMOST`,
   which child windows ignore, leaving the container behind the WebView2
   sibling.
5. **Viewport calibration.** Chromium keeps its own cached frame metrics and
   withholds a tab strip/address bar even after styles are stripped, and it
   settles that layout only after being shown inside the new parent. Rust
   iteratively measures the page viewport through CDP
   (`window.innerWidth/innerHeight/devicePixelRatio`), derives
   `frame_x` and `chrome_v` (`measure_viewport_fit`), and repositions Edge so
   the page viewport fills the container exactly (`fit_client_bounds` +
   `set_browser_bounds`), repeating up to 5 times. The Win32 resize/raise calls
   also run on the UI thread; only the CDP measurement is awaited on the async
   worker. Edge is placed above the container's top so its own chrome is
   clipped away. The derived offsets are stored on `BrowserRuntime`
   (`frame_offset`, `chrome_offset`) and reused for every resize.
6. **Shared automation (Python).** When the panel starts the browser, React
   reads the real WebSocket URL through `browser_get_cdp_endpoint` and sends
   `browser_action { action: "start", cdp_ws_url }`. The Python bridge's
   `_ensure_browser_engine` creates a Patchright engine configured with that
   CDP endpoint (or replaces a standalone/previous-endpoint engine first).
   Patchright's `BrowserLifecycle._connect_over_cdp` attaches with
   `chromium.connect_over_cdp(ws_url)` and reuses the existing browser context.
   It never owns or closes the shell's browser/tabs on teardown.
7. **Tab identity contract.** In CDP-attached mode `TabManager` adopts every
   page in the shared context (including pages created by Rust) and uses the
   page's CDP `targetId` (`Target.getTargetInfo`) as its tab id. Rust's tab
   ids are the same CDP target ids, so UI commands, agent tools and tab events
   refer to the same tab. The UI also forwards tab switches to the engine
   (best-effort `switch_tab`) so agent actions without a `tab_id` hit the
   visible tab.
8. **Shutdown.** Closing the app's last tab closes Edge; the frontend resets to
   the stopped state and the next start relaunches (Rust's reuse check detects
   the missing page target). App exit calls `shutdown_browser`, which kills the
   Edge tree through the Job Object and destroys the container.

### 3.3 Process and Failure Invariants
- At most one Edge process tree exists per app process; a second instance
  cannot be launched while a live runtime exists (serialized + reuse check).
- Killing the app kills the sidecar (Job Object / graceful shutdown) and Edge
  (Job Object), and removes temporary browser profiles.
- Browser chrome is clipped by the container; the page viewport is verified in
  physical pixels against the surface rectangle by the PoC and by calibration
  assertions.

### 3.4 Verified Evidence and Limits
- `cargo test --lib` (all unit tests, including 63+ pass baseline) and
  `cargo test --test link_args_smoke` verify the manifest embedding for every
  link target.
- `cargo test --lib browser_embed_and_shared_instance_poc -- --ignored` proves
  on a real display: `SetParent` re-parenting, chrome clipping, 800×600
  physical viewport match, and bidirectional CDP sharing with Patchright
  (~4.9s total including browser launch and calibration).
- Real GUI verification (Tauri dev build, interactive desktop): opening the
  right panel launches Edge and embeds it as a child of the Tauri window's
  `STATIC` container; the container is the first child in z-order, above
  WebView2; the Edge page (New tab page) renders inside the KRYTH browser
  panel's surface with KRYTH's own toolbar/tab bar above it; closing the right
  panel hides the container (`visible=False`) with no floating Edge over the
  UI; reopening shows the same live tab again. Evidence:
  `docs/release/evidence/browser-native-embed/01-edge-embedded-in-panel.png`.
- Live Python shared-CDP check against the Rust-launched Edge
  (`ws://127.0.0.1:9222/...`): Patchright attached over CDP, listed the same
  page target id Rust/Edge reported, evaluated in the live tab, and left Edge
  alive after shutting the engine down.
- The PoC and GUI verification depend on an interactive Windows session:
  WebView2/Edge native windows cannot be driven in a headless session
  (`0x8007139F`), so GUI-level acceptance for this path requires a desktop
  session.
