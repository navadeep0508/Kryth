# KRYTH DOM Selector Architecture Mapping

## 1. Authoritative Implementation Sources

KRYTH's DOM selector and browser inspection system spans three layers:

1. **Python Structured Perception & Observation (`tools/browser/observation.py`)**
   - `ObservedElement`: grounded interactive element with `@eN` reference (`ref`), `tag`, `role`, `label`, `placeholder`, `value`, `name`, `element_id`, `href`, `disabled`, `readonly`, `checked`, `visible`, `enabled`, `in_viewport`, `in_modal`, `in_iframe`, `in_shadow`, `frame_context`, `type_attr`.
   - `BrowserObservation`: bounded snapshot (`MAX_TEXT_CHARS=4000`, `MAX_ELEMENTS=200`, `MAX_HEADINGS=40`, `MAX_LANDMARKS=40`) with explicit `source` (`dom | accessibility | screenshot | mixed`), `active_modal`, `scroll_position`, `inaccessible_frames`, `console_errors`, `stale` flag, `get_element(ref)`, and `is_stale_ref(ref)`.
2. **Rust WebView2 Injected Selector Engine (`apps/desktop/src-tauri/src/browser/mod.rs` -> `window.__krythDom`)**
   - **Root Traversal (`collectRoots`)**: Walks `document`, open `shadowRoot` trees (up to depth 6), and accessible same-origin `iframe` documents (up to depth 5), recording `inaccessible_frames` for cross-origin frames.
   - **Visibility & Occlusion (`isVisible`, `deepElementFromPoint`, `scrollAndCheckOcclusion`, `findActiveModal`)**: Checks computed `display`, `visibility`, `opacity > 0.02`, non-zero bounding rect, modal/cookie-banner detection (`dialog[open]`, `[aria-modal="true"]`, `[role="dialog"]`), and hit-testing at element center across Shadow DOM & iframes.
   - **Element Indexing & References (`collectSnapshot`, `SNAPSHOT_CAP`)**: Clears prior `[data-kryth-ref]`, prioritizes candidates by bucket (`0: inModal`, `1: inViewport`, `2: offscreen`) and visual reading order (`absTop`, `absLeft`), stamps `data-kryth-ref="eN"`, and formats `@eN tag[role=...][type=...]#id[name=...] [ctx]: "label"`.
   - **Multi-Strategy Selector Resolution (`findTarget(rawSel, preferInputs)`)**:
     1. `@eN` reference lookup -> `[data-kryth-ref="N"]` across all collected roots (DOM, shadow roots, iframes).
     2. Direct CSS selector lookup (`r.root.querySelector(rawSel)`) across all roots.
     3. Semantic text/attribute fallback (`aria-label`, `placeholder`, `name`, `title`, `textContent`) over interactive elements (`preferInputs` narrows to `input, textarea, select, [contenteditable="true"], [role="textbox"], [role="combobox"]`).
   - **Set-of-Mark Overlay (`renderSoM` / `clearSoM`)**: Draws bounding boxes (`#kryth-som-overlay`) with `@eN` badges directly over visible indexed elements.
   - **Action Verification (`runWithDelta`)**: Uses a `MutationObserver` + URL delta + `findActiveModal` + `window.__krythGetErrors()` to report `url_changed`, `dom_mutated`, `active_modal`, `console_errors`, and `outcome` (`acknowledged | acknowledged_error | dispatched_unconfirmed | not_dispatched`).
3. **Visual Selection & CDP Inspection (`apps/desktop/src-tauri/src/browser/visual_selection.js`, `cdp.rs`, `cdp_events.rs`, `cdp_file_upload.rs`)**
   - `window.__krythVisual`: Interactive hover/click element picker, React fiber component & `_debugSource` resolution, Vite stylesheet ownership (`stylesheetRegistry`, `cssSourcesOf`), and non-destructive scoped CSS preview rules (`data-kryth-vdm-target`).
   - Rust CDP bridge (`call_cdp`): `DOM.getDocument`, `DOM.querySelector`, `DOM.setFileInputFiles` (resolving `@eN` via `resolve_upload_selector`), `CSS.getMatchedStylesForNode`, `Page.captureScreenshot` (PNG signature + IHDR validation).

---

## 2. Feature Matrix (Code-Verified Only)

| Capability | Supported | Source | Notes / Limitations |
|---|---|---|---|
| `@eN` Reference Indexing (`data-kryth-ref`) | Yes | `browser/mod.rs:2442-2463`, `observation.py` | Bounded per observation snapshot; stale refs detected by `is_stale_ref` |
| CSS Selector Lookup | Yes | `browser/mod.rs:2502-2507` | Searches main doc, open shadow roots, same-origin iframes |
| Semantic Locator Fallback | Yes | `browser/mod.rs:2508-2529` | Matches `aria-label`, `placeholder`, `name`, `title`, `textContent` |
| Shadow DOM & Same-Origin Iframe Traversal | Yes | `browser/mod.rs:2273-2298` | Cross-origin iframes counted as `inaccessible_frames` |
| Occlusion & Active Modal Detection | Yes | `browser/mod.rs:2311-2364, 2566-2603` | Detects covering overlays/dialogs before click |
| Visual Element Highlighting & SoM Overlay | Yes | `browser/mod.rs:2718-2761`, `visual_selection.js` | Interactive visual mode + `@eN` bounding boxes |
| Real PNG Screenshot Capture via CDP | Yes | `cdp.rs:1-374` | Uses WebView2 `Page.captureScreenshot` |
| XPath Selector Engine | Partial / Fallback | Not primary in `findTarget` | `findTarget` prioritizes `@eN` -> CSS -> semantic text |
| Native Windows File Picker (UIA) | Yes (Standalone) | `tools/browser/native_file_picker.py` | Uses `pywinauto` UIA for `#32770` / `CabinetWClass` dialogs |

---

## 3. Desktop UI Integration Plan

The KRYTH Browser panel will provide:
1. **Standard Browser Mode** (default): Address bar, back/forward/reload, multi-tab management (`browser_list_tabs`, `browser_switch_tab`, `browser_close_tab`), live WebView2 surface / screenshot preview, agent pause/resume/takeover/stop controls, and concise action timeline.
2. **Advanced Selector Inspector Mode** (toggleable drawer):
   - Trigger `snapshot` / `renderSoM` / `clearSoM` / `browser_visual_mode` directly on the active tab.
   - Display indexed `@eN` elements (`tag`, `role`, `label`, `ctx` badges: `modal`/`viewport`/`iframe`/`shadow`), match validation & selector tester (`findTarget` / CSS match count), CDP `DOM.getDocument` / `CSS.getMatchedStylesForNode` output, console errors, and action outcome/recovery diagnostics.
