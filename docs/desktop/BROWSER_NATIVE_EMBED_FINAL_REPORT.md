# KRYTH Desktop — Native Browser Embed & Shared CDP Final Report

Date: 2026-12-20
Scope: browser subsystem (Rust shell, React panel, Python Patchright engine), manifest/link fix, GUI verification, deep audit and final evidence.

## 1. CDP Reliability Verdict

**PASS for the shared-instance model on a real interactive Windows desktop.**

Verified evidence:

1. **PoC (`browser_embed_and_shared_instance_poc`) — passed in 4.89 s.** Real Edge launched headed with CDP, `SetParent` re-parenting (`IsChild`, `GetParent`, `GetAncestor` agree), page viewport 800×600 physical matches the 800×600 container, Rust reads Patchright's `"Patchright-Set"` title, Patchright observes Rust's `"Rust-Set"` / `about:blank#kryth-poc`.
2. **Real Tauri app GUI — passed.** Opening KRYTH's right panel launches Edge, embeds it as a visible child of the Tauri window's `STATIC` container, and the Edge page renders inside the KRYTH browser panel (KRYTH toolbar + tab bar above it). Closing the panel hides the native surface (`container visible=False`); reopening shows the same live tab again. Evidence: `docs/release/evidence/browser-native-embed/01-edge-embedded-in-panel.png`.
3. **Shared CDP in the real app — passed.** With the rebuilt dev sidecar, opening the panel produced this sidecar log:
   `Patchright connected to existing browser via CDP: ws://127.0.0.1:9222/devtools/browser/5a925c6f-...`
   No headless Patchright Chromium was launched (process scan showed only the one Edge tree, parented to the app pid 2756).
4. **Direct Python shared-CDP probe against the Rust-launched Edge — passed.** Patchright attached over `ws://127.0.0.1:9222/devtools/browser/...`, listed the same page target id Edge reported (`EA579...` in run 1, `881A8F...` in run 2), evaluated JS in the live tab (`innerWidth 536`, `innerHeight 678`), and left Edge alive after `engine.shutdown()` (`edge_alive_after_shutdown True`).

Limits of this verdict: see section 7.

## 2. What Was Built

- The right-panel browser is a real shell-owned Microsoft Edge instance — no iframe, no screenshot polling, no frame stream.
- React reports its CSS-pixel surface rect to Rust; Rust creates a `STATIC` child container on the Tauri window and re-parents Edge's `Chrome_WidgetWin_1` window into it with `SetParent`.
- Edge chrome is clipped away; a CDP measurement loop calibrates Chromium's internal frame/chrome offsets so the page viewport fills the panel in physical pixels.
- Python Patchright attaches over CDP to the same Edge (`chromium.connect_over_cdp`) and adopts the shell's pages using CDP target ids as tab ids, so UI actions, agent tools and tab events refer to the same tabs.
- Tab/navigation events are pumped from Rust's single persistent CDP connection to React (`browser://tabs`, `browser://navigated`).

## 3. Deep Audit — Bugs Found and Fixed

| # | Bug | Root cause | Fix |
|---|-----|-----------|-----|
| 1 | Link failure `LNK1123` (duplicate MANIFEST) / missing manifest on `--lib` harness | `tauri_build` linked a manifest into `resource.lib` via `-arg-bins`, while `build.rs` also added `/MANIFEST:EMBED` via plain `-arg`; `--lib` harness got no manifest at all and failed with `STATUS_ENTRYPOINT_NOT_FOUND` (`TaskDialogIndirect` from ComCtl32 v5) | `build.rs`: `tauri_build::try_build(Attributes::new().windows_attributes(WindowsAttributes::new_without_app_manifest()))`, and a single `cargo:rustc-link-arg=/MANIFEST:EMBED` + `/MANIFESTINPUT:kryth.manifest` for all targets; `kryth.manifest` added; `tests/link_args_smoke.rs` guards against re-opening the hole |
| 2 | Leaked Edge process/profile when `browser_create` failed after launch | No cleanup on `?` between launch and runtime ownership | `EdgeLaunchGuard`: drop closes the Job Object (kills Edge tree) and removes the temporary profile |
| 3 | Reused runtime could point at a dead Edge or a browser whose last tab closed | Reuse only checked a local flag | Reuse now requires connected CDP **and** `Target.getTargets` reporting a `page`; otherwise `shutdown_browser` then relaunch |
| 4 | Runtime stored before `find_main_window` succeeded | Partial runtime left behind on window discovery failure | Runtime is stored only after window discovery succeeds |
| 5 | `detachedFromTarget` left stale tab/session when CDP omits `targetId` | Event handler only looked up by `targetId` | Resolve target via the session-id map when `targetId` is absent |
| 6 | Python `browser_action {action: "start", cdp_ws_url}` launched a standalone headless Chromium instead of attaching to Edge; teardown closed shared tabs | Frontend start path did not use/update a CDP-attached engine | `service._ensure_browser_engine(cdp_ws_url)` used by both action paths; engine recreated when endpoint changes; lifecycle tracks `_cdp_attached`, skips closing shared context/browser, also listens for `disconnected` |
| 7 | Python tab ids did not match Rust/Edge target ids, so UI and agent referred to different tabs | TabManager generated its own ids and ignored pre-existing pages | In CDP mode `TabManager` adopts existing pages and uses CDP `targetId` (`use_cdp_ids`, `_resolve_cdp_tab_id`, `_adopt_page`, `sync`) |
| 8 | Native Edge surfaced floating over KRYTH UI after switching/closing the right-panel tab | `KrythManagedBrowser` unmount hid nothing (native child is not in the React tree); no hide call on close | On unmount, best-effort `browserSetSurface { visible: false }` with last rect; UI tab switch forwards `switch_tab` to Python engine (best effort) |
| 9 | Concurrent `browser_set_surface` calls created two `STATIC` containers; `SetParent` check saw the other container and failed (`[embed] SetParent returned but the parent did not stick: GetAncestor=0x30a84 expected 0x30a82`) | Race between React start effect, `ResizeObserver` and visibility change (tokio multi-thread) | Added `AppState.browser_surface_lock` (async mutex) held for the whole `browser_set_surface` call |
| 10 | Surface placed off-panel/off-window (blank gray panel; container extended beyond window right edge) | `browser_set_surface` added `client_screen_origin(parent)` to a rect that `CreateWindowExW`/`MoveWindow` expect in **parent-client** coordinates → window position counted twice | Scale only: `x = rect.x * scale`, `y = rect.y * scale`; removed unused `client_screen_origin` |
| 11 | `ShowWindow` on the container hung `browser_set_surface` forever (container stayed hidden; log stopped before "visibility applied") | Container created/shown on a tokio worker thread with no message pump; showing a cross-process Chromium child requires the owning thread to pump window messages | Added `run_on_main_thread` helper (Tauri `Window::run_on_main_thread` + tokio oneshot); container creation, `SetParent`/embed, bounds/resize/raise and show/hide now run on Tauri's UI thread; only CDP viewport measurement runs on the async worker |
| 12 | Panel stayed gray after embedding even when visible and correctly positioned; z-order showed `WRY_WEBVIEW` above the container | `HWND_TOP_Z` was defined as `(HWND)-1`, which is **`HWND_TOPMOST`**, not `HWND_TOP` (`(HWND)0`); child windows ignore `HWND_TOPMOST`, so `SetWindowPos` never raised the container | `HWND_TOP_Z = HWND(0)` with corrected comment; `raise_container` now puts the container first in sibling z-order (`TOP[0] Static`, `TOP[1] WRY_WEBVIEW`) |

Additional audit checks that passed without changes: CDP command routing/timeout, target adoption on browser create, navigation/history/reload/stop via CDP, `browser_create` single-instance reuse, and the manifest regression test.

## 4. Files Changed

Rust / Tauri:
- `apps/desktop/src-tauri/build.rs` — manifest strategy (`new_without_app_manifest` + single manifest link arg)
- `apps/desktop/src-tauri/kryth.manifest` — new, ComCtl32 v6 manifest
- `apps/desktop/src-tauri/tests/link_args_smoke.rs` — new regression test for manifest/link args
- `apps/desktop/src-tauri/src/lib.rs` — browser commands, launch/cleanup guard, reuse check, surface lock, `run_on_main_thread` surface operations, coordinate fix, calibration
- `apps/desktop/src-tauri/src/browser/mod.rs` — runtime/tab registry/CDP pump; `detachedFromTarget` session resolution
- `apps/desktop/src-tauri/src/browser/embed.rs` — `HWND_TOP` constant fix, embedding/calibration helpers
- (unchanged from earlier PoC work: `apps/desktop/src-tauri/src/browser/cdp.rs`, `browser/poc.rs`)

Frontend:
- `apps/desktop/src/kryth/KrythManagedBrowser.tsx` — hide native surface on unmount, forward `switch_tab` to Python engine, surface reporting

Python:
- `kryth/bridge/service.py` — `_ensure_browser_engine(cdp_ws_url)` for both browser action paths
- `tools/browser/patchright_engine/lifecycle.py` — `_cdp_attached`, shared-browser teardown safety, `disconnected` handling
- `tools/browser/patchright_engine/tabs.py` — CDP page adoption, target-id tab ids
- `tools/browser/patchright_engine/engine.py` — TabManager CDP mode + `sync()`, shutdown does not close shared tabs

Docs / evidence:
- `docs/desktop/ARCHITECTURE.md` — updated design, surface contract, invariants, verified evidence
- `docs/desktop/BROWSER_NATIVE_EMBED_FINAL_REPORT.md` — this report
- `docs/release/evidence/browser-native-embed/01-edge-embedded-in-panel.png` — live GUI screenshot

Build artifacts (git-ignored): `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` rebuilt from updated Python (81.14 MB); `target/debug/binaries/...` refreshed by `cargo build`.

## 5. Verification Evidence

| Check | Result |
|-------|--------|
| `cargo build --offline` (apps/desktop/src-tauri) | clean (debug build) |
| `cargo test --offline --lib` with repo `.venv/Scripts` on PATH | **63 passed; 0 failed; 1 ignored** (PoC); live sidecar test passed |
| `cargo test --offline --test link_args_smoke` | passed (earlier in this work; manifest/link unchanged since) |
| `cargo test --offline --lib browser_embed_and_shared_instance_poc -- --ignored` | passed in 4.89 s (earlier in this work) |
| Frontend `npx tsc -b` | exit 0 |
| Frontend `npx vitest run` | 4 files / 15 tests passed |
| Python focused tests (`tests/test_browser_webview_tool.py tests/test_patchright_engine.py tests/test_browser_navigation_url_fix.py tests/test_bridge_service.py`) | **67 passed** in 26.19 s |
| Python full baseline (earlier in this work) | 1188 passed, 4 skipped |
| `scripts/smoke_sidecar_browser.py` against rebuilt sidecar | PASS (packaged sidecar starts, authenticates, browser task commands present) |
| Live Python shared-CDP probe vs Rust-launched Edge | attach OK, same target id, eval OK, Edge alive after shutdown |
| Real app + rebuilt sidecar | log: `Patchright connected to existing browser via CDP: ws://127.0.0.1:9222/...`; no headless Chromium launched; Edge page visible in panel; container top of z-order; close hides surface; reopen re-shows live tab |

Cleanup checks after verification: app, sidecar, app-owned Edge tree and Vite dev server stopped; port 1420 free; no `kryth-*` leftovers; the user's own `msedge` processes were not touched.

## 6. Performance Observations (measured, debug builds)

- PoC end-to-end (launch Edge headed + CDP + embed + viewport fit + Patchright shared check): **4.89 s**.
- Viewport calibration in a real GUI run: **3 CDP measure/fit rounds in ≈0.97 s** (`10:20:04.65` → `10:20:05.62`), landing at viewport 670×848 physical vs 672×848 container (≤2 px tolerance in loop).
- Sidecar startup in debug/dev logs: ~8–13 s to ready (existing behavior; not changed here).
- No polling loop or frame streaming was introduced: surface updates are event-driven (`ResizeObserver` + visibility), browser events arrive over the persistent CDP connection.
- No speedup is claimed for startup or rendering; the changes are correctness fixes.

## 7. Limitations and Follow-ups

1. **Interactive desktop required.** WebView2/Edge native windows cannot be driven in a headless session (`0x8007139F` on WebView2). GUI acceptance must run in an interactive Windows session.
2. **Dev-only sidecar rebuild.** The sidecar binary rebuilt here is the git-ignored dev binary. Release packaging must run `scripts/build_desktop_bridge.ps1` (or the project's release pipeline) to ship the updated Python code in the installer.
3. **Graceful app-close path not UI-exercised.** The GUI run was closed with a force stop; the Job Object kill-on-close and orphan checks were verified by process inspection, not by clicking the window's Close button.
4. **Not every interaction was UI-tested.** Verified: panel open/auto-start, embedded render, panel close (hide), panel reopen (show same tab), rebuilt sidecar CDP attach. Tab switching inside the panel, drag-resizing the right panel, modal overlay blocking, and agent-driven actions through the full bridge (beyond `start`) were covered by unit tests / direct CDP probes, not by exhaustive on-screen interaction.
5. **Win32 thread-affinity and z-order behavior are GUI/manual evidence.** They are not covered by automated tests (unit tests cannot create the real Tauri window/Edge pair). A future regression test could factor the surface logic behind a testable seam.
6. **`scripts/smoke_sidecar_browser.py` leaves a child sidecar with PyInstaller onefile.** In this run the smoke script's `proc.terminate()` stopped the bootloader but a PyInstaller child (`--onefile`) survived; it was killed manually. This is a smoke-script cleanup issue, not the app's sidecar supervision (the app uses a Job Object and cleaned up in our process checks).

## 8. Reproduce

```powershell
# from repo root, with Vite dev server on 127.0.0.1:1420
$env:KRYTH_WORKSPACE_ROOT = "C:/Users/navadeep/AppData/Local/Temp/kryth-gui-check"
$env:PATH = "C:/Users/navadeep/Documents/projects/kryth/.venv/Scripts;$env:PATH"
cd apps/desktop/src-tauri
cargo run --offline
```

Then open a conversation, click **Open right panel**, and verify that the Edge New tab page renders below KRYTH's browser toolbar/tab bar. Sidecar stderr should show `Patchright connected to existing browser via CDP: ws://127.0.0.1:9222/...` and no `Patchright browser launched (... headless=True)` line.
