# KRYTH DOM + Patchright Mapping

## Goal
Keep one source of truth for how the desktop browser maps DOM inspection, visual selection, and bridge actions to Patchright, without exposing raw selectors in the default UI.

## Current flow
- Frontend browser panel sends `browser_action` commands through `krythClient.browserAction(...)`.
- The bridge routes `browser_action` to `PatchrightBrowserEngine`.
- Engine exposes inspect, frame, navigation, upload, and download handlers.
- The desktop app renders Patchright frames as images and shows selected-element details when inspect mode is active.

## Inspection path
- `inspect_point`: map click coordinates through current frame size to page coordinates, then use Patchright point inspection.
- `inspect_element`: use element metadata for selected items, not raw CDP dumps.
- `clear_highlight`: remove any temporary overlay and clear the selected-element display.

## Browser chrome rules
- One tab bar: tabs + close + new tab on the left; expand and split toggle on the right.
- One toolbar: back, forward, reload, URL pill, overflow menu.
- Default UI hides raw DOM selectors and inspector internals.
- Dev mode only can expose selectors or internal metadata.

## Upload/download rules
- Upload uses the active tab and a decorated file picker through native bridge.
- Download targets a selector on the active tab and stores the saved path for opening.
- Both operations return `{ ok, action, tabId, url, title, error, retryable }` or equivalent structured result.

## Boundaries
- Do not apply dark filters to webpage content.
- Do not render raw HTML/JSON dumps below the viewport in default mode.
- Do not show system paths in tabs.

## Files
- `tools/browser/patchright_engine/interaction.py`
- `tools/browser/patchright_engine/engine.py`
- `tests/test_patchright_engine.py`
- `apps/desktop/src/kryth/KrythManagedBrowser.tsx`
- `apps/desktop/src/kryth/KrythRightPanel.tsx`
- `apps/desktop/src/services/krythClient.ts`
- `apps/desktop/src/services/krythStore.ts`
