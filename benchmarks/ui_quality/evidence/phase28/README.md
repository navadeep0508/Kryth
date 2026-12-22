# Phase 2.8 evidence — one genuine WebView2 capture

Captured: 2026-12-10 01:59 (local), from the running KRYTH desktop app.

## How it was captured

No bridge command was added and the sidecar protocol did not change.
The transport is the app's own `browser_action` / `browser_open` Tauri commands
— the same commands the desktop frontend calls when it receives
`browser_action_request`.

```
live_desktop_capture.py
  -> CDP on the app UI webview (WebView2 remote debugging, localhost only)
  -> window.__TAURI_INTERNALS__.invoke('browser_open', ...)
  -> window.__TAURI_INTERNALS__.invoke('browser_action', {action: capture_screenshot})
  -> Rust browser::BrowserManager::execute_action
  -> WebView2 child webview -> Page.captureScreenshot
  -> PNG written by the Rust shell -> validated and copied here
```

The app was started with
`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333`, so the
debug port exists only for that run. No bridge token was used or logged.

## Result

| Item | Value |
| --- | --- |
| Page | `http://127.0.0.1:<port>/saas_landing.html` (served from `baseline/`) |
| CSS viewport (live) | 1440 x 900 (`window.innerWidth` / `innerHeight`) |
| Device pixel ratio | 1.25 |
| PNG | `saas_landing_desktop.png` — 1800 x 1125 px, 52,829 bytes |
| SHA-256 | `dace63a94d47b26bc78cb53bce837efd5e32ebcc206a3d2d14ec88f9c037d9e1` |
| Blank check | not blank: 41,538 sampled pixels, 63 luminance bands, variance 876.71 |
| Computed styles | 22 live elements, no issues; viewport 1440x900, document 1440x900 |
| visual_quality findings | 8 (typography off the project type scale) |
| Baseline files | untouched (read-only use) |

Files:

- `saas_landing_desktop.png` — the real PNG.
- `saas_landing_desktop_computed_styles.json` — live computed styles.
- `saas_landing_desktop_evidence.json` — full run record (actions, viewport, capture fields, DOM audit).

## Known constraint

`browser_set_bounds` / the `resize_viewport` action clamp the browser pane to the
main window client area, so a 1440x900 pane needs a window at least that big.
`browser_open` does not clamp and was used here. Tablet and mobile viewports are
not tested yet (Phase 2.8 scope ends at the first desktop capture).
