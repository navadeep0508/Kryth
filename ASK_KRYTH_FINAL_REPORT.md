# Ask KRYTH Final Report

## Architecture changes

- Reused the existing browser Visual Design Mode as the Ask KRYTH selection mode.
- Added an Ask KRYTH toolbar control (`data-testid="ask-kryth-toggle"`, aria-label "Ask KRYTH") that toggles the existing selection mode.
- Added multi-element selection collection in the workspace store (`selectedElements`, `addSelectedElement`, `removeSelectedElement`, `clearSelectedElements`, `setSelectedElements`).
- Selection mode stays active after each pick; a floating toolbar shows the count with Done and Cancel.
- Added structured element-context serialization in `apps/desktop/src/components/inspectorUtils.ts`.
- Added stale-context detection by page URL and tab id.
- Updated `PromptInput` to show a grouped, expandable "Selected elements · N" attachment with per-entry removal and Clear all.
- Internal element context is sent through a separate `internal_context` field in the agent request; it is not appended to the visible chat message.
- Python bridge combines the internal context into the agent prompt while emitting `agent_start` with only the user-visible text.
- Context-flow diagnostics are opt-in behind `KRYTH_ASK_DEBUG=1`; production runs write nothing, and page content is never logged.

## Files changed

- `apps/desktop/src/store/workspaceStore.ts`
- `apps/desktop/src/panels/BrowserPanel.tsx`
- `apps/desktop/src/components/PromptInput.tsx`
- `apps/desktop/src/bridge/client.ts`
- `apps/desktop/src/hooks/useBridge.ts`
- `kryth/bridge/service.py`
- `scripts/verify_ask_kryth_context.py`
- `apps/desktop/src/components/inspectorUtils.ts`
- `apps/desktop/src/components/inspectorUtils.test.ts`
- `ASK_KRYTH_FINAL_REPORT.md`

## Existing components reused

- Visual selection store and `selectedElement`.
- ElementInspector and source intelligence.
- Rust clipboard command.
- PromptInput composer and attachment chips.
- BrowserPanel visual mode toggle.

## New functionality

- Multi-element Ask KRYTH selection with duplicate prevention.
- Selection count toolbar with Done/Cancel.
- Grouped, expandable attachment in the composer.
- Internal-only element context delivery to the agent.
- Clean visible chat messages without raw `<browser_element_context>`.

## Test results

- Frontend: 291 passed (27 files), re-run on 2026-12-14.
- TypeScript: `npm run type-check` exit 0, re-run on 2026-12-14.
- Python bridge service: 24 passed, re-run on 2026-12-14.
- Rust: not re-run in this pass.

## Packaged sidecar

- `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` was rebuilt from the current
  `kryth/bridge/service.py` with PyInstaller 6.22.3 (44,328,999 bytes, 2026-12-14 20:12).
- SHA-256: `b7cbc918518f438472dc281da784ec0a235a49803d4ee5365bc31b4dae7518a6`.
- The same binary is now in `target/debug/binaries/` and `target/release/binaries/`, so both the dev app
  and the release app start the rebuilt sidecar. All three copies have the same hash.
- `--describe` returns `serviceName=kryth-bridge`, `bridgeProtocolVersion=1.0`.

## Runtime verification

A scripted bridge client (`scripts/verify_ask_kryth_context.py`) starts the bridge on a loopback port,
logs in with a test token, and sends the same `submit_prompt` payload the composer sends with
`internal_context` set. Each run records the user-visible `agent_start` message and the assistant reply.

| Scenario | Launcher | Visible message clean | Assistant reply |
| --- | --- | --- | --- |
| `single` | Python source | yes | "Build faster with KRYTH" |
| `multi` (two elements) | Python source | yes | "The selected element ids are hero-title and primary." |
| `second` | Packaged sidecar | yes | "The selected element's selector is `#primary` and its text is "Get started"." |

- The model-boundary trace confirms the context block is present in the model input for every run.
- The desktop release app was launched and its sidecar reached a ready port in the discovery file. That
  launch used the older release-folder copy of the sidecar; the release folder has since been refreshed
  to the rebuilt binary, but a launch with that copy was not repeated while the dev app held the bridge lock.

## Physical mouse verification

- Not run in this pass. Physical selection in the running app still needs a person at the mouse.
  The bridge-level runs above use the exact composer payload, so the remaining gap is the click path only.

## Known limitations

- Inspector simple/advanced reorganization not performed; existing inspector layout retained to avoid regressions.
- Element focus/open-source shortcuts in attachment are best-effort.
- Multi-element persistence across navigation follows existing clear-on-navigate behavior.
- Physical mouse selection was not exercised in this pass.

## Remaining failures

- None in the checks run.

## Exact evidence paths

- `benchmarks/ui_quality/evidence/ask_kryth/acceptance.json`
- `benchmarks/ui_quality/evidence/ask_kryth/context_flow_single.json`
- `benchmarks/ui_quality/evidence/ask_kryth/context_flow_multi.json`
- `benchmarks/ui_quality/evidence/ask_kryth/context_flow_second.json`
- `benchmarks/ui_quality/evidence/ask_kryth/runtime_events_*.jsonl`
- `benchmarks/ui_quality/evidence/ask_kryth/runtime_context_flow.jsonl`
- `ASK_KRYTH_FINAL_REPORT.md`
