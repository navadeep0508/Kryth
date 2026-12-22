# Phase 4.0.1 — Visual Design Mode: selection architecture

This document records the selection design before implementation. It reuses the
existing WebView2 child, the existing `browser_action`/eval path and the existing
Tauri command layer. No new browser, CDP manager or bridge protocol is added.

## Existing pieces reused

- `apps/desktop/src-tauri/src/browser/mod.rs` owns one child WebView2 per tab
  (`kryth-browser-<tab_id>`), injects `KRYTH_INIT_SCRIPT` on every page, and
  evaluates page scripts through `BrowserManager::eval_and_wait`.
- `attach_windows_web_message_handler` already receives
  `window.chrome.webview.postMessage` JSON from the page and resolves pending
  evals. It is extended to accept unsolicited selection messages.
- `browser_open`, `browser_action`, `browser_set_bounds` and the React
  `BrowserPanel` toolbar already exist. Visual Design Mode adds one toolbar
  toggle and one small selection card.
- `useWorkspaceStore` already holds browser UI state (`browserMode`,
  `browserPaused`, `previewUrl`). It gains `visualMode` and `selectedElement`.

## Data flow

```
BrowserPanel toggle
  -> invoke("browser_visual_mode", { tabId, enabled })
  -> BrowserManager::set_visual_mode appends install/uninstall to the tab script
  -> child WebView2 page:
       pointermove  -> hover outline (fixed, pointer-events:none, shadow DOM)
       click        -> preventDefault, capture element data, draw selected outline
       postMessage  -> { __kryth: true, __krythSelection: true, tabId, payload }
  -> attach_windows_web_message_handler (Rust, per tab)
  -> emit_to("main", "browser:selection", { tab_id, payload })
  -> BrowserPanel listener -> useWorkspaceStore.setSelectedElement
  -> selection card shows tag, selector, rect and computed-style summary
```

Clear: `invoke("browser_visual_clear", { tabId })` evaluates
`window.__krythVisual.clearSelection()` in the page and clears the store.
Disable: `browser_visual_mode { enabled: false }` evaluates `uninstall()`, which
removes the shadow host and every listener.

## Overlay rules

- The overlay lives in a shadow root on a fixed `div` appended to
  `document.documentElement`, `z-index: 2147483647`, `pointer-events: none`.
- Hover and selected outlines are separate boxes drawn from
  `getBoundingClientRect()`; the selected element's own border is never touched.
- `scroll` (capture) and `resize` listeners re-position both boxes, so the
  outline follows scrollable containers and the viewport.
- `elementFromPoint` returns the deepest element; the overlay is transparent to
  hit testing, so it can never be selected.
- Disabling removes the host and listeners and restores normal interaction.

## Selector generation

1. Use `#id` when the id is unique and does not start with a digit.
2. Otherwise try `tag.class` when that selector is unique.
3. Otherwise build a `parent > child` path using `:nth-child()`/`:nth-of-type()`,
   stopping at a unique id ancestor. The result resolves back to the element.

## Element data shape (JSON)

```
identity:    tag, id, classes, selector, role, accessible_name
layout:      rect{x,y,width,height,top,right,bottom,left}, display, position,
             flex{direction,justify,align,gap}, grid{template_columns,
             template_rows,gap}, padding{...}, margin{...}
typography:  font_family, font_size, font_weight, line_height, color, text_align
appearance:  background_color, border, border_radius, opacity, overflow
metadata:    url, tab_id, viewport{width,height}, timestamp (epoch ms)
```

## Files changed

- `apps/desktop/src-tauri/src/browser/visual_selection.js` (new) — the injected
  script; also imported by the vitest unit tests, so there is one implementation.
- `apps/desktop/src-tauri/src/browser/mod.rs` — include the script, per-tab mode
  state, re-inject after navigation, selection event from the web-message
  handler, clear/uninstall helpers.
- `apps/desktop/src-tauri/src/lib.rs` — `browser_visual_mode`,
  `browser_visual_clear`, `browser_report_selection` commands registered.
- `apps/desktop/src/store/workspaceStore.ts` — `visualMode`, `selectedElement`,
  typed `VisualSelectionData`, setters.
- `apps/desktop/src/panels/BrowserPanel.tsx` — toolbar toggle, selection card,
  `browser:selection` listener, clear on tab switch/navigation/unmount.
- `apps/desktop/src/browser/visualSelection.test.js` (new) — selector, identity,
  rect, style, overlay lifecycle, clear, tab/navigation cleanup.

## Boundaries

- No cross-origin iframe or shadow-DOM selection is claimed; the script only
  sees the top document it is injected into.
- No page HTML/CSS is modified permanently.
- No editing, style controls or natural-language change is implemented here.
