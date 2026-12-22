# Phase 4.0.2 — Visual Element Inspector

Extends Visual Design Mode with a read-only property inspector. It reuses the
existing per-tab child WebView2, the injected `visual_selection.js`, the
`browser:selection` event and the `VisualSelectionData` store type. No editor, no
new browser subsystem, no new agent.

## Data flow

```
click in page -> visual_selection.js extractElementData()
  -> postMessage -> attach_windows_web_message_handler
  -> emit_to("main", "browser:selection", { tab_id, payload })
  -> BrowserPanel: full payload -> setSelectedElement
     { update: "rect", selector, rect, responsive } -> mergeSelectedRect
  -> ElementInspector (read-only)

Inspector "Refresh" -> invoke("browser_visual_refresh")
  -> BrowserManager::refresh_visual_selection -> wv.eval(
       window.__krythVisual.refreshSelection())
  -> full payload again
```

Live updates are throttled by `requestAnimationFrame` and de-duplicated with a
JSON key, so a scroll that does not change the rect sends nothing. A
`ResizeObserver` on the selected element is disconnected on clear, on selection
change and on uninstall; scroll/resize listeners are removed with the mode.
Full extraction happens only on click and on Refresh.

## Files

- `apps/desktop/src-tauri/src/browser/visual_selection.js` — extra computed
  fields, `sendRectUpdate`/`scheduleRectUpdate`, `refreshSelection`, observer
  lifecycle, `getState().observingSelected` and `listenerCount`.
- `apps/desktop/src-tauri/src/browser/mod.rs` —
  `refresh_visual_selection`.
- `apps/desktop/src-tauri/src/lib.rs` — `browser_visual_refresh` (registered).
- `apps/desktop/src/store/workspaceStore.ts` — extended
  `VisualSelectionData`, `SelectionRectUpdate`, `mergeSelectedRect`.
- `apps/desktop/src/components/inspectorUtils.ts` — color parsing, gradient and
  URL summaries, box-model computation, clipboard copy.
- `apps/desktop/src/components/ElementInspector.tsx` — the inspector panel.
- `apps/desktop/src/panels/BrowserPanel.tsx` — viewport/inspector flex row,
  rect merge, refresh, clear on tab switch and on URL change.
- Tests: `visualSelection.test.js`, `inspectorUtils.test.ts`,
  `ElementInspector.test.tsx`, `visualSelectionStore.test.ts`.
- Probe: `benchmarks/ui_quality/visual_inspector_probe.py`.

## Inspector content

| Section | Fields |
| --- | --- |
| Identity | tag, id, classes, selector + copy, role, accessible name, page URL + copy |
| Layout | x/y/width/height, top/right/bottom/left, display, position, box-sizing, z-index, overflow X/Y, flex direction/justify/align/gap, grid columns/rows/gap |
| Spacing | four-sided box model (margin/border/padding/content), margin/padding/border widths, gap |
| Typography | family, size, weight, line height, letter spacing, align, decoration, transform, color + swatch |
| Appearance | background + swatch, background image/gradient summary, border + swatch, radius, opacity, box shadow, visibility, cursor |
| Responsive | viewport, DPR, element size, inside viewport, overflows parent + sides |

Sections collapse independently. The panel scrolls, long values wrap with
`break-all` and keep a `title`, every color value has a swatch and a copy action,
and missing values render as `—`. The empty and refreshing states are explicit.
Color swatches are painted from the computed value; transparent and gradient
backgrounds show a checkerboard or the gradient summary, never a false color.

## Measured evidence

Debug build `target/debug/kryth-desktop.exe` with
`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333`; fixture
served on `127.0.0.1`; **real Win32 `SendInput`** mouse into the child
`Chrome_RenderWidgetHostHWND`. Five targets were clicked:

| Target | Selector | Inspector size | Box-model content |
| --- | --- | --- | --- |
| Heading | `#title` | 231.2 × 59.2 | 231.2×59.2 (margin-bottom 4) |
| Button | `#primary` | 119.08 × 34.4 | 89.48×16.8 (border 0.8, padding 8/14) |
| Image | `#pic` | 64 × 44 | 64×44 |
| Nested | `#para > strong:nth-child(1)` | 84.4 × 21.6 | 84.4×21.6 |
| Scroller child | `#deep` | 105.89 × 34.4 | 76.29×16.8 (border 0.8, padding 8/14) |

Each target ran 78 comparisons between (a) the page's own
`getComputedStyle()`/`getBoundingClientRect()` and the payload, and (b) the
payload and the rendered inspector rows, including the box-model content text.
**390 checks, 0 failures.** Viewport during inspection: 310×392 CSS px, DPR 1.25.

| Check | Result |
| --- | --- |
| Empty state before selection | inspector visible, Refresh/Clear disabled |
| Identity/accessible name | `button` / `#primary` / role `button` / “Primary action” |
| Colors | `rgb(255, 255, 255)` text, `rgb(91, 91, 214)` background, swatch rendered |
| Box model | from computed border/padding/margin and the border-box rect |
| Scroll | `#title` Top `24 → -96` after `scrollY 120`; page rect `-96`; overlay matched |
| Resize (real `SetWindowPos`) | viewport `310×392 → 420×464`; inspector Viewport and Element rows updated to the new page rect |
| Refresh | inline background changed to `rgb(220, 38, 38)`; inspector Background updated after Refresh; page computed value identical |
| Clear | inspector returned to empty state; page `selectedTag: null`, overlay hidden |
| Navigation | selected `button` before; after `after.html` inspector empty, page state `selectedTag: null`, `observingSelected: false` |
| Tab switch | selected `h1#after-title`, then “New browser tab”; inspector empty |
| Observer/listener cleanup | page state after navigation: `listenerCount: 5`, `observingSelected: false`; unit tests assert disconnect on clear/uninstall |

Screenshots (whole app window, real UI):

- `00_inspector_empty_app.png`, `heading_app.png`, `button_app.png`,
  `image_app.png`, `nested_app.png`, `scrollable_child_app.png`
- `inspector_top_app.png`, `inspector_middle_app.png`,
  `inspector_bottom_app.png` (identity/layout, spacing/box model,
  appearance/responsive)
- `scroll_after_app.png`, `resize_after_app.png`, `refresh_after_app.png`,
  `clear_app.png`, `navigation_app.png`, `tab_switch_app.png`
- Page-only captures: `*_page.png`
- `selection_*.json` for each target, `inspector_report.json` (all checks).

## Tests and builds

- `npx vitest run` (5 files): **43 passed** — selection script 17, inspector
  utils 10, inspector component 9, store merge/clear 4, existing BrowserPanel 3.
- `npm run type-check`: exit 0.
- `cargo check --offline`: exit 0. `cargo build --offline`: exit 0.

## Verified limitations

- Top document only; no cross-origin iframe or shadow-DOM traversal claim.
- Content dimensions in the box model are inferred from the border-box rect
  minus border and padding, and are labelled as inferred. Non-rectangular or
  transformed elements can differ from the CSS content box.
- Box-model thickness is capped at 24px for readability; the numeric labels and
  all rows are exact computed values.
- Color swatches are painted from computed colors; gradients are summarized as
  text, not rendered as a swatch.
- The Responsive section measures one viewport; it does not claim responsive
  behavior across breakpoints.
- Selection is not restored after navigation or a tab switch (stale data is
  cleared by design).
- Copy uses the Clipboard API and is unit-tested with a mocked clipboard; the
  real app's clipboard write was not exercised by the probe.
- Mouse-driven verification only; no keyboard selection was added.

## Reproduce

```bash
cd apps/desktop/src-tauri && cargo build --offline
cd apps/desktop && npm run dev
cd apps/desktop/src-tauri && \
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
  ./target/debug/kryth-desktop.exe
rtk python benchmarks/ui_quality/visual_inspector_probe.py
```

The probe starts the mode itself, so launch the app fresh (the toolbar state is
not persisted, but a probe re-run expects a clean window).
