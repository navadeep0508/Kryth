# Phase 4.0.3 — Visual Style Editing

Extends Visual Design Mode with reversible browser preview editing, per-property
history, and viewport preview. Source apply was **not** implemented: the audit
found no reliable element-to-source mapping, so the phase stops before source
editing as the brief requires.

Status: **Implemented, unit-tested, build-verified and real-WebView2-tested.**
Source persistence is **not verified** because it is **not implemented**.

## 1. Source-mapping audit (stage A)

| Candidate | Finding | Reliable? |
| --- | --- | --- |
| React component boundaries | The embedded page is arbitrary. React Fiber debug sources (`_debugSource` file/line) require the React Babel transform or React DevTools, and neither is enabled in KRYTH or guaranteed in a user project. | No |
| Source maps | `vite.config.ts` emits source maps only for debug builds of the desktop UI. The embedded browser has no source-map-aware node API; CDP `DOM`/`CSS` return computed styles and node ids, not file positions. | No |
| Dev-server metadata | `browser_action`/`browser:state` expose URL, title and viewport. No module graph or HMR metadata links a DOM node to a file. | No |
| File/symbol infrastructure | `workspace_read_file`, `workspace_write_file(workspace_root, file_path, expected_content, content)` (optimistic concurrency), `workspace_search`, `git_diff` exist and are safe to reuse. None of them resolve a DOM node. | N/A |
| AST / language server | `tools/lsp/manager.py` returns diagnostics only; `context/repo_map.py` is a regex text map. Neither owns a DOM-to-symbol index. | No |

**Conclusion:** a CSS selector does not identify a source location here. A
selector-to-file guess would violate the brief, so there is no Apply control and
no diff/approval interface. The Edit panel states this in the UI. `git_diff`
and `workspace_write_file` remain available for a future phase that has a
verified mapping.

## 2. Preview implementation (stages B and C)

```
Edit control -> validatePreviewValue() (TS allowlist)
  -> BrowserPanel history/store (per tab + selector)
  -> invoke("browser_visual_preview", op, property, value)
  -> BrowserManager::preview_visual_style (Rust allowlist + value guard)
  -> wv.eval("window.__krythVisual.previewSet(...)")
  -> <style id="__kryth_vdm_preview_style">
       [data-kryth-vdm-target="kryth-N"] { property: value !important; }
  -> refreshSelection() -> browser:selection -> inspector computed values
```

- The page's inline styles and stylesheets are never modified. Each selected
  element gets a synthetic `data-kryth-vdm-target` token; rules are scoped by
  that token in a dedicated style element.
- Values are checked three times: TypeScript control rules, the Rust property
  allowlist and value guard, and `CSS.supports()` plus a character allowlist in
  the page.
- 29 editable properties in five groups: colors (text, background, border),
  typography (family, size, weight, line height, letter spacing, align),
  spacing (margin/padding sides, gap), appearance (radius, border width, border
  style, opacity, box shadow) and dimensions (width, height, min/max width and
  height).
- Inspect mode keeps the complete 4.0.2 read-only inspector. Edit mode adds the
  controls, a modified dot, the applied value, a per-field reset, and the
  history bar (Undo, Redo, Reset, Clear page, "N changed").
- History is per `tabId::selector`: ordered property changes, ignored no-op
  values, redo stack cleared on a new change, reset recorded as a change to
  `null`. Switching tabs keeps each tab's page previews and history; turning
  the mode off clears the page previews explicitly.
- Viewport preview uses the existing child WebView2 DevTools channel:
  `Emulation.setDeviceMetricsOverride` / `clearDeviceMetricsOverride` through
  `browser_visual_viewport` (no second browser).

## 3. Real WebView2 evidence (stage F)

Debug app, fixture served on `127.0.0.1`, real Win32 mouse for selection, real
inspector controls driven through the app DOM. All values below were read from
`getComputedStyle()` and the inspector, not from mocks.

| Check | Result |
| --- | --- |
| Heading `#title` font size | 22px → **32px**; Undo → 22px; Redo → 32px; Reset Font size → 22px |
| Button `#primary` background | `rgb(91, 91, 214)` → **`rgb(220, 38, 38)`** |
| Button padding top | 8px → **18px** |
| Button margin bottom | 0px → **24px** |
| Button border radius | 8px → **16px**; Undo → 8px; Redo → 16px |
| Reset all (button) | background, padding, margin and radius returned to the originals |
| Clear page | page restored; no preview style element remains |
| History UI | "4 changed"; modified dot on the changed field; Undo/Redo enabled only when available |
| Tab isolation | new tab inspector empty; returning to tab 1 kept `rgb(37, 99, 235)` and the modified marker |
| Viewport 1440 × 900 | `innerWidth/Height` = 1440/900; inspector row `1440 × 900`; no horizontal overflow (1425 = 1425) |
| Viewport 768 × 1024 | 768/1024; inspector row matches; no horizontal overflow (753 = 753) |
| Viewport 390 × 844 | 390/844; inspector row matches; no horizontal overflow (375 = 375) |
| Element in viewport | `#primary` inside the viewport at all three widths |
| Fit | restored the native viewport (310 × 392) |
| Source apply | no Apply control; UI states that source apply is unavailable |

Probe result: `complete: true`, `problems: []`, 13 app screenshots. Data:
`edit_report.json`.

Screenshots:

- `heading_before_app.png`, `heading_preview_app.png`, `heading_reset_app.png`
- `button_before_app.png`, `button_preview_app.png`, `button_reset_app.png`,
  `button_clear_page_app.png`
- `edit_history_top_app.png` (Undo/Redo/Reset/Clear page bar and controls)
- `tab_switch_app.png`
- `viewport_1440x900_app.png`, `viewport_768x1024_app.png`,
  `viewport_390x844_app.png`, `viewport_fit_app.png`
- Page-only: `heading_preview_page.png`, `button_preview_page.png`

## 4. Tests and builds

- `npx vitest run` (8 files): **82 passed, 0 failed** — selection script 25,
  inspector component 16, style validation 12, inspector utils 10, preview store
  7, history 5, selection store 4, BrowserPanel 3.
- `npm run type-check`: exit 0.
- `cargo test --offline`: **71 passed** (includes the new viewport-guard test).
- `cargo build --offline`: exit 0.

Coverage includes input validation, the CSS allowlist, preview apply/reset,
unsafe values, undo/redo order, duplicate suppression, reset one/all, tab
isolation, minimal store updates, observer/preview cleanup, and the source-
mapping unavailable state (no Apply control).

## 5. Known limitations

- **No source editing or diff/approval UI.** No verified mapping, so no patch,
  diff, approval, formatting, test or reload-persistence step exists.
- Page screenshots through `Page.captureScreenshot` did not answer while a
  device-metrics override was active (60s timeout). Viewport evidence therefore
  uses numeric page metrics plus whole-app screenshots; the emulated page is
  scaled inside the native view.
- Previews are page-scoped and are kept across tab switches by design. Turning
  the mode off clears them; a reload discards them. Elements re-created by the
  page lose their token and therefore their preview.
- Preview rules use `!important`; they show the intended result at the current
  viewport, not a merged stylesheet change, and are not a substitute for editing
  media queries.
- The three viewport presets are emulated sizes, not real devices.
- Color inputs show a swatch; the exact modified value is printed under the
  field. Inline validation errors show under the field.
- Clipboard copy remains unit-tested with a mocked clipboard.

## 6. Reproduce

```bash
cd apps/desktop/src-tauri && cargo build --offline
cd apps/desktop && npm run dev
cd apps/desktop/src-tauri && \
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
  ./target/debug/kryth-desktop.exe
rtk python benchmarks/ui_quality/visual_edit_probe.py
```

Launch the app fresh. The probe resets the mode, closes tab 1, opens the
fixture, and verifies the listed interactions.
