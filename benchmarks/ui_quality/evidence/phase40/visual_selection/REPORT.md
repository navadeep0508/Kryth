# Phase 4.0.1 — Visual Design Mode: click-to-select

This phase adds element selection to the existing embedded WebView2 browser. It
reuses the one browser subsystem: the per-tab child WebView2, the
`browser_action` eval path, and the Tauri command layer. No new browser, CDP
manager, bridge protocol or agent was added.

## Architecture

```
BrowserPanel "Select" toggle
  -> invoke("browser_visual_mode", { tabId, enabled })
  -> BrowserManager::set_visual_mode  (per-tab state + wv.eval)
  -> child page runs visual_selection.js:
       pointermove -> fixed hover box (shadow DOM, pointer-events:none)
       click       -> prevent default, capture data, draw selected box
       postMessage -> { __kryth: true, __krythSelection: true, payload }
  -> attach_windows_web_message_handler
  -> emit_to("main", "browser:selection", { tab_id, payload })
  -> BrowserPanel -> useWorkspaceStore.setSelectedElement
  -> selection card (tag, selector, rect, computed-style summary, Clear)
```

Design document: `docs/PHASE_4_0_1_VISUAL_SELECTION_ARCHITECTURE.md`.

Files changed:

- `apps/desktop/src-tauri/src/browser/visual_selection.js` (new; also the unit
  test subject, so there is one implementation).
- `apps/desktop/src-tauri/src/browser/mod.rs` — `include_str!`, per-tab mode
  set, re-inject after navigation, selection event, clear/uninstall.
- `apps/desktop/src-tauri/src/lib.rs` — `browser_visual_mode`,
  `browser_visual_clear`, `browser_report_selection` registered.
- `apps/desktop/src/store/workspaceStore.ts` — `visualMode`,
  `selectedElement`, typed `VisualSelectionData`.
- `apps/desktop/src/panels/BrowserPanel.tsx` — toolbar toggle, selection card,
  `browser:selection` listener, clear on tab switch/navigation/unmount.
- `apps/desktop/src/browser/visualSelection.test.js` (new).
- `benchmarks/ui_quality/fixtures/visual_selection/` (new fixture pages).
- `benchmarks/ui_quality/visual_select_probe.py` (new real-input probe).

## Real app evidence

Debug build `apps/desktop/src-tauri/target/debug/kryth-desktop.exe`, launched
with `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333`. The
fixture was served on `127.0.0.1`; the probe sent **real** Win32 `SendInput`
mouse moves and clicks to the child `Chrome_RenderWidgetHostHWND`.

Live page viewport: 588×392 CSS px, DPR 1.25 (captures 735×490 px). The pane
HWND rect was `[419,181,1007,573]`; `WindowFromPoint` at its centre returned the
same HWND.

| Check | Result |
| --- | --- |
| Mode toggle (toolbar click) | `aria-pressed` true, button text `Selecting` |
| Page install | `installed: true`, `tabId: "tab-1"`, `hasOverlay: true`, 5 listeners |
| Real hover | `hoverTag: "button"`, `hoverVisible: true` |
| Real click | `selectedTag: "button"`, `selectedVisible: true` |
| React panel | `button#primary · #primary / rect 32, 176 · 119.08×34.4 · block · 14px Arial · color rgb(255,255,255) · bg rgb(91,91,214)` |
| Scroll survival | selected box top `176px → 76px` after `scrollY 100`; `selectedVisible: true` |
| Clear (panel button) | `page_cleared: true`, `panel_gone: true`, `lastSelection: null` |
| Disable | `installed: false`, `hasOverlay: false`, `listenerCount: 0`, host removed |
| Normal browsing | real click on a link with the mode off reached `after.html` |

### Actual selection JSON (abridged)

```json
{
  "identity": {
    "tag": "button", "id": "primary", "classes": ["btn", "primary"],
    "selector": "#primary", "role": "button",
    "accessible_name": "Primary action"
  },
  "layout": {
    "rect": {"x":32,"y":176,"width":119.08,"height":34.4,
             "top":176,"right":151.08,"bottom":210.4,"left":32},
    "display": "block", "position": "static",
    "flex": {"direction":"row","justify":"normal","align":"normal","gap":"normal"},
    "grid": {"template_columns":"none","template_rows":"none","gap":"normal"},
    "padding": {"top":"8px","right":"14px","bottom":"8px","left":"14px"},
    "margin": {"top":"0px","right":"0px","bottom":"0px","left":"0px"}
  },
  "typography": {
    "font_family":"Arial","font_size":"14px","font_weight":"400",
    "line_height":"normal","color":"rgb(255, 255, 255)","text_align":"center"
  },
  "appearance": {
    "background_color":"rgb(91, 91, 214)",
    "border":"0.8px solid rgb(91, 91, 214)",
    "border_radius":"8px","opacity":"1","overflow":"visible"
  },
  "metadata": {
    "url":"http://127.0.0.1:54795/select.html","tab_id":"tab-1",
    "viewport":{"width":588,"height":392},"timestamp":1796929515741
  }
}
```

Full payload: `visual_selection_report.json` → `selection_json`.

### Edge cases (real clicks)

| Case | Selected |
| --- | --- |
| Nested text | `strong` — selector `#para > strong:nth-child(1)`, name “nested text” |
| SVG | `circle` — selector `#icon > circle:nth-child(1)` |
| Image | `img#pic` — role `img`, name “Sample image” |
| Element inside a scrollable container | `button#deep` — selector `#deep` |
| Element near the viewport edge | `button#edge` — selector `#edge` |

The fixture also contains a fixed `z-index: 2147483000` layer with
`pointer-events: none`; selection still worked, and the overlay uses
`z-index: 2147483647` inside its own shadow root.

### Screenshots

- `01_mode_enabled_app.png` — toolbar shows `Selecting`, fixture loaded.
- `02_hover_page.png` — cyan hover outline on “Primary action”.
- `02_hover_app.png` — same hover in the full app window.
- `03_selected_page.png` — persistent indigo/white ring on “Primary action”.
- `03_selected_app.png` — full app: ring, React selection card with tag,
  selector, rect and style summary.
- `04_after_scroll.png` — ring still on the button after scrolling.

## Unit tests and builds

- `rtk npx vitest run src/browser/visualSelection.test.js src/panels/BrowserPanel.test.tsx`
  → 2 files, **15 tests passed** (11 selection: selector generation, identity,
  role/name, rect serialization, style extraction, overlay lifecycle,
  idempotent install, hover, click JSON, clear, navigation/tab reinstall; 4
  existing BrowserPanel tests).
- `rtk npm run type-check` → exit 0.
- `rtk cargo check --offline` → exit 0; `rtk cargo build --offline` → exit 0.

## Limitations

- Only the top document is inspected. Cross-origin iframe and shadow-DOM
  selection are not claimed or implemented.
- While the mode is on, clicks select instead of activating the page. That is
  the mode's purpose; disabling removes every listener and restores browsing.
- Real input was verified at one page size (588×392 CSS); other sizes were not
  re-tested with the real mouse.
- No keyboard-driven selection was added in this phase.
- The selection card is a summary, not the full property inspector
  (Phase 4.0.2+).
