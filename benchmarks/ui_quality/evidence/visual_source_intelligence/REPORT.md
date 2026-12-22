# Visual-to-Source Intelligence — Implementation and Acceptance Report

Date: 2026-12-12
Repository: `C:\Users\navadeep\Documents\projects\kryth`
Application: `apps/desktop` (Tauri 2 + React + WebView2)
Fixture: `apps/desktop/fixtures/source_mapping/`

## 1. Root cause of the original failure

The production page reported `UNAVAILABLE no metadata` and could not resolve matched CSS. There were five separate defects:

1. **JSX annotations never reached production builds.** `kryth-source-plugin.mjs` had
   `apply: 'serve'`, so `data-kryth-source` attributes existed only on the Vite dev server.
   A production build had no annotations, and React's `_debugSource` is absent in a production
   bundle. The JSX path therefore had no metadata at all.
2. **Vite 8 emits no CSS source maps for production builds.** `build.sourcemap: true` produced
   the JS map only. The old `generate-css-sourcemaps.mjs` wrote a map with the wrong key
   (`sourceContents` instead of `sourcesContent`), merged independent mappings with `;` inside a
   VLQ segment, and never emitted "unmapped" segments. The map was invalid for real decoding.
3. **The CSS resolver computed results and then discarded them.** `resolveCssSources` in
   `BrowserPanel.tsx` ended with `// setCssSourceResolutions(tabId, resolutions) — omitted;
   import removed`. The inspector never received a single CSS resolution.
4. **Generated positions were guessed.** The resolver always used column 0 and the rule's
   inferred line, and ignored the real generated position of the rule in the stylesheet text.
   On a minified one-line CSS bundle that maps to whatever the first VLQ segment points at.
5. **Unmapped generated CSS inherited the previous mapping.** A source map only records authored
   rules; without one-field (generated-only) segments, a Tailwind utility after an authored rule
   resolved to that rule's file and then failed workspace verification as `INVALID`.

## 2. Files changed

| File | Change |
|---|---|
| `apps/desktop/fixtures/source_mapping/kryth-source-plugin.mjs` | JSX annotations now run in production builds too (removed `apply: 'serve'`). |
| `apps/desktop/fixtures/source_mapping/kryth-css-sourcemap-plugin.mjs` | New build plugin: real CSS source maps from the final CSS text plus authored files, exact rule positions, `sourcesContent`, and generated-only segments for unmapped rules. |
| `apps/desktop/fixtures/source_mapping/vite.config.mjs` | Adds the CSS map plugin, deterministic CSS-module names (`kryth_[name]__[local]`), and preview port 5200. |
| `apps/desktop/fixtures/source_mapping/generate-css-sourcemaps.mjs` | Deleted (invalid map generator). |
| `apps/desktop/fixtures/source_mapping/validate-css-map.mjs` | New validator: decodes the real map, checks six authored rules and one unmapped Tailwind utility. |
| `apps/desktop/src/lib/cssSourceMap.ts` | New engine: VLQ decode/validate, mapping lookup with generated-only segments, `sourceMappingURL`, media-scope and selector search, source URL/`sourceRoot` resolution, CSS-module selector recovery, status helper. |
| `apps/desktop/src/lib/cssSourceMap.test.ts` | New tests for VLQ, invalid maps, multi-source lookup, minified positions, media scope, source resolution. |
| `apps/desktop/src/lib/cssResolution.ts` | New async resolver: CDP matched rules → stylesheet ID/text → map → VLQ → workspace verification, cancellation, caching, honest status values. |
| `apps/desktop/src/lib/cssResolution.test.ts` | New negative/positive tests with a fake context (missing map, invalid JSON/VLQ, path escape, stale selection, inline CSS, modules, CDP IDs). |
| `apps/desktop/src/panels/BrowserPanel.tsx` | Wired the resolver, per-selection cancellation token, results stored in the store, open-source handler, removed ~400 lines of duplicated broken parsing. |
| `apps/desktop/src/components/ElementInspector.tsx` | New `Matching CSS` section (selector, declarations, stylesheet ID/URL, generated position, map, original file/line/column, status, Open/Copy), `Open` for verified JSX, `VERIFIED/INFERRED/UNAVAILABLE` labels, computed-styles section. |
| `apps/desktop/src/store/workspaceStore.ts` | Extended `CssSourceResolution`, `VisualCssSource.declarations`, `RevealLineTarget.startColumn`, `openFileAtLine` column support. |
| `apps/desktop/src/panels/EditorPanel.tsx` | Reveal at line **and column**. |
| `apps/desktop/src/store/bridgeStore.ts` | Added the missing `ComputerUseSessionData` import/initial value (pre-existing typecheck break). |
| `apps/desktop/src-tauri/src/browser/cdp_file_upload.rs` | New `cdp_get_matched_styles_for_selector` (DOM.querySelector → CSS.getMatchedStylesForNode). |
| `apps/desktop/src-tauri/src/lib.rs` | New commands `browser_css_matched_styles_for_selector` and `browser_fetch_text` (http/https only, 8 MB cap), both registered. |
| `apps/desktop/src-tauri/src/browser/visual_selection.js` | Matched rules now carry real declarations; collection cap raised from 12 to 24 so authored rules are not crowded out by preflight. |
| `apps/desktop/package.json` | `fixture:build`, `fixture:serve`, `fixture:dev` scripts. |

## 3. Architecture and integration

```
DOM selection (visual_selection.js)
        ├── data-kryth-source ──► browser_verify_source (Rust) ──► JSX status
        └── css_sources ──► resolveCssSources (TS)
                              ├── CSS.getMatchedStylesForNode (stylesheet id + range)
                              ├── CSS.getStyleSheetText / browser_fetch_text
                              ├── sourceMappingURL ──► browser_fetch_text(map)
                              ├── VLQ lookup (cssSourceMap.ts)
                              └── browser_verify_css_source (Rust, workspace guard)
                                        └── setCssSourceResolutions ──► Matching CSS section
```

The JSX and CSS paths are independent: each has its own request, status and reason. A CSS
`ERROR`/`UNAVAILABLE` row never changes the JSX `VERIFIED` row (seen in the dev-server run,
where JSX was `VERIFIED` and every CSS row was `UNAVAILABLE`/`ERROR` because dev CSS has no map).

Security: every resolved file goes through `resolve_workspace_path`, which canonicalizes, rejects
system roots, and rejects paths that escape the workspace. `browser_fetch_text` accepts only
`http(s)` and caps the body at 8 MB. No frontend approval or file enforcement was added.

## 4. Production fixture build

```
cd apps/desktop
npm run fixture:build
[kryth-css-source-maps] assets/index-B_9FHBgV.css: 8 mapped rules of 743, 0 ambiguous selectors skipped
✓ built in 2.02s
```

Artifacts: `dist/assets/index-B_9FHBgV.css`, `index-B_9FHBgV.css.map`, `index-*.js`,
`index-*.js.map`, `dist/index.html` (links the CSS asset). The CSS ends with
`/*# sourceMappingURL=index-B_9FHBgV.css.map */`.

Production JSX metadata is present in the JS bundle, for example:

```
data-kryth-source:"C:/Users/navadeep/Documents/projects/kryth/apps/desktop/fixtures/source_mapping/src/Hero.tsx:9:7"
```

## 5. CSS source-map artifact validation

`node fixtures/source_mapping/validate-css-map.mjs` (real decode of the emitted map):

| Selector | Generated | Original | Line text |
|---|---|---|---|
| `.external-card` | 1:36 | `theme.css:6:1` | `.external-card {` |
| `.responsive-title` | 1:179 | `theme.css:18:1` | `.responsive-title {` |
| `.external-card h3` | 1:132 | `theme.css:13:1` | `.external-card h3 {` |
| `.kryth_Hero-module__hero` | 1:327 | `Hero.module.css:1:1` | `.hero {` |
| `.kryth_Hero-module__title` | 1:452 | `Hero.module.css:10:1` | `.title {` |
| `.kryth_Hero-module__badge` | 1:516 | `Hero.module.css:16:1` | `.badge {` |
| `.px-4` (Tailwind) | 1:23718 | **no mapping** | — |

Result: `All 6 authored CSS rules mapped; Tailwind utility has no mapping.` (exit 0).
`sourcesContent` is present for all three sources; source paths are build-time absolute paths, not
hardcoded strings.

## 6. Real CDP request/response evidence

- `browser_css_get_style_sheet_text` returned the real minified bundle; the map URL was parsed
  from its final `sourceMappingURL` comment.
- `browser_css_matched_styles_for_selector` returned real stylesheet IDs. The inspector showed
  `stylesheet id: style-sheet-17908-4` for `#tailwind-button` utilities and `.external-card h3`.
- For preflight rules (`*, ::before, ::after`) the CDP response carried no stylesheet ID; the UI
  shows `stylesheet id: —` instead of guessing one.
- Generated positions in the UI match the validator: `.external-card h3` at `1:132`,
  `.responsive-title` at `1:179`.

## 7. DOM selection evidence

Driven in the running app against `http://127.0.0.1:5200/` (see `e2e_flow.json`). The page-side
selection record for `#external-title`:

```json
{
  "identity": { "tag": "h3", "id": "external-title", "classes": ["responsive-title"], "selector": "#external-title", "role": "heading", "accessible_name": "External stylesheet rule" },
  "layout": { "rect": { "x": 24, "y": 171.35, "width": 119.76, "height": 34 } },
  "css": [".external-card h3", ".responsive-title", ".external-card h3, .responsive-title", "*, ::before, ::after, ::backdrop"]
}
```

The overlay state reported `hoverVisible: true`, `selectedVisible: true`, `selectedRect`
matching the element. Every element was selected twice (repeat selection) without stale data.

## 8. CSS source-mapping evidence (production UI)

`#external-title` inspector rows (verbatim from the app DOM):

```
VERIFIED  .external-card h3  AUTHORED  color: rgb(16,24,40)  font-size: 18px
stylesheet id: style-sheet-17908-4
url: http://127.0.0.1:5200/assets/index-B_9FHBgV.css
generated: .../index-B_9FHBgV.css:1:132
map: .../index-B_9FHBgV.css.map
original: C:/.../fixtures/source_mapping/src/theme.css:13:1
reason: VERIFIED: mapped 1:132 to .../theme.css:13:1 and verified '.external-card h3' in the workspace.

VERIFIED  .responsive-title  AUTHORED  color: rgb(23,92,211)  font-size: 22px
generated: 1:179  original: .../theme.css:18:1
```

`#hero-badge` (CSS module): `VERIFIED .kryth_Hero-module__badge` → `Hero.module.css:16:1`, after
recovering the authored selector `.badge` for workspace verification.

Tailwind utilities (`.px-4`, `.py-2`) are honestly `UNAVAILABLE` with the reason that no mapping
covers the generated position. The inline style element is reported as `INLINE`. Preflight rules
report `UNAVAILABLE` ("not found in the real stylesheet text") instead of a false location.

## 9. JSX/TSX evidence (production)

All four tested elements were `VERIFIED` against real files and lines:

| Element | JSX status | Location |
|---|---|---|
| `#tailwind-button` | VERIFIED | `.../src/App.tsx:15:9` |
| `#hero-badge` | VERIFIED | `.../src/Hero.tsx:9:7` |
| `#nested-copy` | VERIFIED | `.../src/Hero.tsx:19:5` |
| `#external-title` | VERIFIED | `.../src/App.tsx:32:9` |

Production does not use `_debugSource`; these come from build-time `data-kryth-source`.
The component name is a minified production symbol (`<ee />`), so it is shown as real metadata
rather than a source of truth.

## 10. Workspace verification evidence

- `browser_verify_source` confirmed `<button>` at App.tsx line 15, `<span>` at Hero.tsx line 9.
- `browser_verify_css_source` confirmed `.external-card h3` in `theme.css` and `.badge`
  (module-recovered selector) in `Hero.module.css`.
- Unit tests cover path escape (`../outside.tsx`), missing files, and out-of-range lines; the
  existing Rust tests still pass. No security check was weakened.

## 11. Editor navigation evidence

- Clicking `Open` on a verified JSX location opened `Hero.tsx` (tab present, file content visible).
- Clicking `Open` on the verified `.responsive-title` CSS row opened `theme.css`; the editor showed
  the file with `.responsive-title` and the declaration at the recorded line.
- `openFileAtLine` now passes `startColumn`; `EditorPanel` reveals `Range(line, column, line, 1)`.

## 12. Live CSS editing evidence

Dev server fixture (`http://127.0.0.1:5199/`, HMR):

1. Selected `#external-title`; computed color `rgb(23, 92, 211)`.
2. Rewrote the authored declaration in `theme.css` (`color: #175cd3` → `#b42318`) through
   `workspace_write_file`, the same file API the editor's save uses.
3. Vite HMR updated the page; re-inspection showed `color: rgb(180, 35, 24)`.
4. Restored the original file; `theme.css` again contains `color: #175cd3;` (verified by grep).

On the production preview the page is a static build, so a CSS edit requires `fixture:build` and a
page refresh; the source map stays valid because the edit kept the line count.

## 13. Negative test results

`src/lib/cssSourceMap.test.ts` and `src/lib/cssResolution.test.ts` (35 tests) cover:

- invalid VLQ character and truncated VLQ → `INVALID`
- empty mappings, no sources, wrong version, non-object map → `INVALID`
- mapping at a generated column that no segment covers → `UNAVAILABLE`
- mapping whose file is outside the workspace → `INVALID` (backend reason preserved)
- source-map fetch failure → `ERROR`
- missing `sourceMappingURL` → `UNAVAILABLE`
- inline style → `UNAVAILABLE`, never assigned to a stylesheet
- CSS-module selector recovery for verification
- cancelled selection returns no rows
- generated-only segments stop attribution to the previous authored rule (fixture validator plus
  a dedicated Tailwind case)

## 14. Performance observations

- Source resolution runs only after a real selection (`browser:selection`), never on pointer move.
- Per tab, stylesheet text and source maps are cached in a capped Map (32 entries, oldest evicted).
- At most 8 rules are resolved per selection; payload collection is capped at 24 rules.
- Each CDP matched-styles response is cached per selector for that selection.
- In-flight requests are cancelled by a per-tab token; results from a stale selection are dropped.
- No new dependencies were added.

## 15. Build and regression results

| Check | Command | Result |
|---|---|---|
| Frontend unit tests | `npx vitest run` | **PASS** — 27 files, 258 tests |
| Fixture build | `npm run fixture:build` | **PASS** — CSS + JS + both maps |
| CSS map validation | `node fixtures/source_mapping/validate-css-map.mjs` | **PASS** — 6/6 authored rules, Tailwind unmapped |
| Rust build | `cargo build` | **PASS** |
| Rust browser tests | `cargo test --lib browser` | **PASS** — 17 passed, 0 failed |
| TypeScript | `npx tsc -b` | **PARTIAL** — passes for every file changed here; the repository currently fails on unrelated in-progress Computer Use files (`App.tsx`, `ComputerUseIndicator.tsx`, `ComputerUseSessionApprovalDialog.tsx`, `useBridge.ts`) that reference store actions that do not exist. Those files changed on disk (20:42–20:50) while this work was running; they are outside this feature and were not modified. |

Python tests were not run because no Python file was changed by this feature.

## 16. Screenshots and evidence files

All under `benchmarks/ui_quality/evidence/visual_source_intelligence/`:

- `source_tailwind_button.png`, `source_hero_badge.png`, `source_external_card.png`,
  `source_nested_copy.png` — inspector with JSX + Matching CSS sections.
- `source_css_edit_dev.png` — inspector after the live CSS edit (dev server).
- `source_inspect_off.png` — editor open after verified-source navigation.
- `e2e_flow.json` — full selection, inspector rows, editor tab and screenshots metadata.
- `edit_flow.json` — edit, HMR result, restore.

Screenshot limitation: `Page.captureScreenshot` captures the Tauri window's own webview. The
inspected page is a native child WebView2 composited separately, so its pixels are absent from
these PNGs (the panel shows the "Internal Webview active" placeholder area). Page state, computed
styles and selection payloads were read from the real child page through
`browser_action { action: 'evaluate' }`, not from a mock.

## 17. Remaining limitations

- **OS-level mouse input was not used.** The page received synthetic `pointermove`/`click`
  events through the app's own evaluate channel. The real listeners, overlay, selection event,
  Rust verification and React inspector all ran, but this is not a physical mouse.
- **Child WebView2 is not exposed on the remote debugging port.** Only the app window
  (`localhost:1420`) appears in `/json/list`, so direct CDP control of the inspected page was not
  possible; `browser_action evaluate` was used instead.
- **Editor typing was not simulated.** The CSS edit was written through `workspace_write_file`
  (the editor's own save path) rather than typed into Monaco; HMR and computed-style updates were
  verified from the real page.
- **Vite dev CSS has no source map.** This is no longer a failure: dev-injected CSS is now
  resolved from the authored file itself (section 18). Production CSS keeps using source maps.
  See the updated limitation note at the end of section 18.
- **Some CDP matched rules have no stylesheet ID** (preflight); the UI shows `—` instead of a
  fabricated ID.
- **Production component names are minified**; the file/line/column remain exact.

## Reproduction

```powershell
cd apps/desktop
npm run fixture:build          # generates dist + CSS map
npm run fixture:serve          # http://127.0.0.1:5200/
npm run dev                    # app UI on :1420
# in another shell:
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9333"
apps/desktop/src-tauri/target/debug/kryth-desktop.exe
```

Then open Browser Preview, navigate to `http://127.0.0.1:5200/`, click **Select**, and choose an
element. Dev fixture with HMR: `npm run fixture:dev` (`http://127.0.0.1:5199/`).

## 18. Direct authored CSS fix (2026-12-12)

### Root cause

Vite's dev server injects `theme.css`, `Hero.module.css` and the Tailwind entry as `<style>`
elements. Each injected style carries `data-vite-dev-id` with the real absolute authored path, and
the injected text contains **no `sourceMappingURL`**. The resolver treated a missing map as a hard
stop, so it returned `UNAVAILABLE` even though it already held the real authored file path. The
file itself is the source of truth in that case and must not require a map.

### Changes

| File | Change |
|---|---|
| `apps/desktop/src/lib/cssResolution.ts` | New `authoredCssCandidate()`: turns the stylesheet identity into a real workspace file (absolute dev id, `file://`, link URL path) and rejects generated output (`assets/`, hashed `index-*.css`, Tailwind, `?direct`). Tries direct verification before any stylesheet text is needed, keeps the source-map path for generated CSS, and carries the honest failure reason forward. |
| `apps/desktop/src/lib/cssResolution.ts` | `CssSourceResolution.sourceType` is `'authored'`, `'source-map'` or `null`. Map rows use the verified line found in the real file. |
| `apps/desktop/src-tauri/src/workspace/mod.rs` | `verify_css_location` now locates the selector at a real rule boundary, supports comma lists split over several lines, returns the actual 1-based `line`/`column`, and returns `ambiguous` when a supplied line does not contain the selector. |
| `apps/desktop/src-tauri/src/workspace/mod.rs` | `SourceVerification` gained optional `line` and `column` fields. |
| `apps/desktop/src/components/ElementInspector.tsx` | Shows `source: direct authored CSS` or `source: source map`; the map row is shown only for map-based resolutions. |
| `apps/desktop/src/store/workspaceStore.ts` | Added `sourceType` to `CssSourceResolution`. |
| `apps/desktop/src/panels/EditorPanel.tsx` | Fixed a pre-existing reveal bug: the pending reveal effect ran before Monaco mounted (`monacoReady` starts true in WebView2) and never re-ran. `editorMountCount` now re-runs the effect after every Monaco mount. |
| `apps/desktop/src/lib/cssResolution.test.ts` | 10 new regression tests (see below). |

Generated CSS is never called authored: the production bundle `assets/index-B_9FHBgV.css`, any
hashed `index-*.css`, Tailwind sources, `?direct` URLs and `generated-css` rules are excluded from
the direct path and keep the source-map pipeline. Inline styles never get a stylesheet.

### Real file contents used for verification

`apps/desktop/fixtures/source_mapping/src/theme.css` (line numbers shown):

```
13  .external-card h3 {
14    color: #101828;
15    font-size: 18px;
16  }
17
18  .responsive-title {
19    color: #175cd3;
20    font-size: 22px;
21  }
22
23  @media (max-width: 600px) {
...
28    .external-card h3,
29    .responsive-title {
30      font-size: 15px;
```

`apps/desktop/fixtures/source_mapping/src/Hero.module.css` line 16 is `.badge {`.

### Real UI evidence — dev server `http://127.0.0.1:5199/` (no CSS source map)

Inspector rows copied from the running app (`direct_css_flow.json`):

```
VERIFIED  .kryth_Hero-module__badge  CSS MODULE
source: direct authored CSS
original: C:/.../fixtures/source_mapping/src/Hero.module.css:16:1

VERIFIED  .external-card h3  AUTHORED
source: direct authored CSS
original: C:/.../fixtures/source_mapping/src/theme.css:13:1

VERIFIED  .responsive-title  AUTHORED
source: direct authored CSS
original: C:/.../fixtures/source_mapping/src/theme.css:18:1

VERIFIED  .external-card h3, .responsive-title  AUTHORED  (max-width: 600px)
source: direct authored CSS
original: C:/.../fixtures/source_mapping/src/theme.css:28:3

UNAVAILABLE  .px-4 / .py-2  AUTHORED
No authored rule was verified and the stylesheet has no sourceMappingURL.
Selector '.px-4' not found as a rule in .../src/index.css.

UNAVAILABLE  [inline-style]  INLINE
Inline style attribute: no stylesheet and no source map.
```

JSX stays independent and `VERIFIED` in the same selections (`App.tsx:32:9`, `App.tsx:15:9`,
`App.tsx:35:9`, `Hero.tsx:9:7`).

### Real UI evidence — production `http://127.0.0.1:5200/` (source map)

```
VERIFIED  .external-card h3   source: source map
generated: assets/index-B_9FHBgV.css:1:132
original: .../theme.css:13:1

VERIFIED  .responsive-title   source: source map
generated: assets/index-B_9FHBgV.css:1:179
original: .../theme.css:18:1
```

`.px-4`, preflight rules and the media-list rule stay honestly `UNAVAILABLE` because the generated
map has a generated-only segment there (`No mapping covers generated 1:275`).

### Editor navigation

Clicking `Open` on the verified `.responsive-title` row opened `theme.css` in both pages. The
editor scrolled to and highlighted line 18; the decoration's line text is `.responsive-title {`.
For the dev media-list row, `Open` targets `theme.css:28:3`.

### Regression tests added (`cssResolution.test.ts`)

Direct authored CSS without a map; dev-injected absolute file id; CSS Module authored selector
recovery; missing selector; wrong line number; missing workspace file; outside-workspace path;
generated bundle without a map; Tailwind utility in the entry CSS; preflight selector skip.
Rust adds line/column assertions and a split selector-list test (`media.css` line 6:3).

### Check results

| Check | Command | Result |
|---|---|---|
| Frontend tests | `npx vitest run` | **PASS** — 27 files, 268 tests |
| Rust CSS/source tests | `cargo test --lib source_verification_tests` | **PASS** — 2 passed |
| Rust browser tests | `cargo test --lib browser` | **PASS** — 17 passed |
| Rust build | `cargo build` | **PASS** |
| TypeScript | `npx tsc -b` | **PARTIAL** — same unrelated Computer Use files as section 15; no error in any file changed here |
| Fixture build | `npm run fixture:build` | **PASS** |
| CSS map validator | `node fixtures/source_mapping/validate-css-map.mjs` | **PASS** — 6/6 authored rules, Tailwind unmapped |

Python tests were not run because no Python file changed.

### Verdict

- **Direct authored CSS:** `VERIFIED`. The selector, declaration block, file, line and column come
  from the real workspace file; no source map is involved.
- **Generated CSS via source map:** `VERIFIED`, unchanged. The real file now also confirms the
  mapped line contains the selector.
- **Generated CSS without authored content:** `UNAVAILABLE`, with the real reason. Nothing is
  fabricated and no inferred path becomes `VERIFIED`.
- **Limitations:** the screenshots still exclude the native child WebView's pixels (the inspector,
  editor and app chrome are captured). The production media-list rule has no mapping and stays
  `UNAVAILABLE`; the dev path resolves it directly to `theme.css:28:3`.

## 19. Tailwind, global resets, computed styles and CSS Modules (2026-12-12)

### Setup and root cause

The fixture's Tailwind config was not used by the build. PostCSS discovered its config from the
working directory and the config's `content` globs were relative, so the build scanned
`apps/desktop` and never generated `.bg-indigo-600`, `.rounded-lg`, `.px-4` and the other classes
the fixture uses. The inspector's computed background and radius were real values of a page that
never had those utilities. The fix: `fixtures/source_mapping/tailwind.config.js` now lists absolute
forward-slash content globs, and `fixtures/source_mapping/postcss.config.js` points
`tailwindcss` at that config. The built CSS went from 46.10 kB / 743 rules to 5.28 kB / 71 rules
and now contains all fixture utilities.

Resolver changes: a stylesheet that is a Tailwind entry (only `@tailwind` directives) is never
reported as the source of its generated rules; preflight selectors are located in the framework
file `node_modules/tailwindcss/lib/css/preflight.css` (v3.4.19); utilities are reported
`UNAVAILABLE` as Tailwind-generated with their real browser-stylesheet position; grouped rules
match on the full selector list from CDP; `MAX_RULES` is 16.

### Live app run

Real KRYTH desktop build (`apps/desktop/src-tauri/target/debug/kryth-desktop.exe`) with
`--remote-debugging-port=9333`, the real inspector, real CDP calls, and the real fixture page.
Workspace root: `apps/desktop`. Dev page: `http://127.0.0.1:5199/`, production preview page:
`http://127.0.0.1:5200/`.

Input limitation: the app window was covered by another window during the run, so Win32 clicks
could not reach the child WebView (`SetForegroundWindow` did not give the child page keyboard
focus). Selection is therefore driven by pointer events dispatched into the real page, which is
the same handler path (`window` capture `pointermove` + `click`, `document.elementFromPoint`) the
real mouse uses. Every row below comes from the app's own resolver and CDP responses, not a mock.

### Element results, dev page (`dev_css_source_intelligence.json`)

`#tailwind-button` — `<button class="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">`.
13 matched rules, 17 CDP matched rules, 12 resolutions. Computed styles from the page and from the
inspector agree on all five checked values: `background-color rgb(79, 70, 229)`,
`border-radius 8px`, `padding-left 16px`, `font-size 14px`, `color rgb(255, 255, 255)`.

```
VERIFIED     *, ::before, ::after                     preflight.css:6:1    (tailwind-preflight)
VERIFIED     button, input, optgroup, select, textarea  preflight.css:167:1 (tailwind-preflight)
VERIFIED     button, select                            preflight.css:188:1  (tailwind-preflight)
VERIFIED     button, [role="button"]                   preflight.css:343:1  (tailwind-preflight)
UNAVAILABLE  button, input:where([type="button"]), …    generated 1:308     (tailwind-generated)
UNAVAILABLE  .rounded-lg / .bg-indigo-600 / .px-4 / .py-2 / .text-sm /
             .font-semibold / .text-white             generated 1:520…1:564 (tailwind-generated)
```

The utilities carry a real browser-stylesheet position but no authored file. The reason text says
so, and no authored path is invented. The `button, input:where(…)` rule is a preflight rule that
the workspace preflight file does not contain; it stays `UNAVAILABLE`, not `VERIFIED`.

`#external-title` — authored `theme.css` + a media rule. 7 matched, 6 resolutions.

```
VERIFIED  .external-card h3               theme.css:13:1  (authored)
VERIFIED  .responsive-title               theme.css:18:1  (authored)
VERIFIED  .external-card h3, .responsive-title  theme.css:28:3  (authored, media (max-width: 600px))
VERIFIED  *, ::before, ::after            preflight.css:6:1
VERIFIED  h1, h2, h3, h4, h5, h6          preflight.css:76:1
VERIFIED  blockquote, dl, dd, h1, …       preflight.css:280:1
```

Computed styles match the inspector: `font-size 15px` (the media rule), `color rgb(16, 24, 40)`.

`#hero-badge` — CSS Module. 3 matched, 2 resolutions.

```
VERIFIED  .kryth_Hero-module__badge   Hero.module.css:16:1  (authored)
VERIFIED  *, ::before, ::after        preflight.css:6:1
```

Computed: `border-radius 999px`, `padding-left 8px`, `background-color rgb(238, 242, 255)`,
`color rgb(67, 56, 202)` — all equal to the inspector values.

`#hero-title` — CSS Module + authored + JSX in one selection. 7 matched, 6 resolutions.

```
VERIFIED  .responsive-title              theme.css:18:1
VERIFIED  .external-card h3, .responsive-title  theme.css:28:3
VERIFIED  .kryth_Hero-module__title      Hero.module.css:10:1
VERIFIED  *, ::before, ::after           preflight.css:6:1
VERIFIED  h1, h2, h3, h4, h5, h6         preflight.css:76:1
VERIFIED  blockquote, dl, dd, h1, …      preflight.css:280:1
```

Computed `font-size 26px` matches. JSX stays independent: `Hero.tsx:9:7`.

`#nested-copy` — arbitrary-value utilities. 5 matched, 4 resolutions.

```
VERIFIED     *, ::before, ::after            preflight.css:6:1
VERIFIED     blockquote, dl, dd, h1, …       preflight.css:280:1
UNAVAILABLE  .text-\[13px\]                  generated 1:542  (tailwind-generated)
UNAVAILABLE  .text-\[\#475467\]              generated 1:556  (tailwind-generated)
```

Computed `font-size 13px`, `color rgb(71, 84, 103)` match the inspector.

### Media query

At a real 390 x 844 viewport the media rule applies: the page reports `font-size: 15px`, and the
`(max-width: 600px)` list rule resolves to `theme.css:28:3` (`VERIFIED`, authored).

### Open and Copy

`Open` on the verified `.responsive-title` row opened
`C:/Users/navadeep/Documents/projects/kryth/apps/desktop/fixtures/source_mapping/src/theme.css`
in the editor; the active tab path, the expected line 18 and the line text `.responsive-title {`
all agree (`graph_ok: true`).

`Copy` on the same row rendered and received a trusted CDP click while the document had focus, but
the label stayed `Copy`; `elementFromPoint` at the button centre reported no hit element, so an
overlay covered it in this automated run. **PARTIAL PASS**: the clipboard write itself is covered
by the `copyText` unit test, but the in-app "Copied" state was not seen in this run.

### Element results, production preview (`prod_css_source_intelligence.json`)

Same five elements, same computed-style equality (5/5 per element) including the Tailwind button
(`rgb(79, 70, 229)`, `8px`, `16px`, `14px`, white). In the built page the CSS comes from one bundle
with a source map, so rows are classified `source-map`: `.external-card h3` and
`.responsive-title` are `VERIFIED` through the map; the media-list rule, the preflight rules and the
utilities are `UNAVAILABLE` because the map has no original segment for them (`No mapping covers…`).
Nothing is shown as authored that is not authored. The production media-list rule therefore stays
`UNAVAILABLE`, as section 18 already reported.

### Checks run

| Check | Command | Result |
|---|---|---|
| Frontend tests | `npx vitest run` | PASS — 277 tests |
| CSS resolution tests | `npx vitest run src/lib/cssResolution.test.ts` | PASS — 34 tests |
| Rust source verification | `cargo test --lib source_verification_tests` | PASS — 2 tests |
| Rust build | `cargo build` | PASS |
| Fixture build | `npm run fixture:build` | PASS — 71 rules, 5.28 kB CSS |
| CSS map validator | `node fixtures/source_mapping/validate-css-map.mjs` | PASS — 6/6 mapped |
| TypeScript | `npx tsc -b` | PARTIAL — only the unrelated Computer Use files listed in section 18 |

### Verdict

- **Tailwind utilities:** `UNAVAILABLE`, classified `tailwind-generated` with a real generated
  position and a clear reason. No authored location is invented.
- **Tailwind preflight / global reset:** `VERIFIED` in the real framework file, `origin: generated`,
  `source: Tailwind preflight`.
- **Direct authored CSS and CSS Modules:** `VERIFIED`, unchanged, both in dev and (map-backed) in
  production.
- **Computed styles:** inspector values equal the page's `getComputedStyle` for background, radius,
  font size, color and padding on all five elements in both pages.
- **Open:** `VERIFIED` end to end. **Copy:** `PARTIAL PASS`, see above.
- **Limitations:** Win32 mouse input could not reach the covered window, so selection used real page
  pointer handlers; screenshots still exclude the native child WebView pixels; the production
  source map does not cover every generated rule, so those rows stay `UNAVAILABLE`.

---

## 20. Final production acceptance: real clipboard Copy and physical mouse selection

Status: **PASS** for Copy and for physical mouse selection in the running Windows desktop app.
Probe: `benchmarks/ui_quality/physical_acceptance_probe.py`.
Raw result: `physical_physical_acceptance.json`. Screenshots: `physical_hover_*.png`,
`physical_selected_*.png`, `physical_copy_feedback_*.png`, `physical_media_390.png`,
`physical_final.png` (real screen pixels of the app window, captured with `ImageGrab`).

### 20.1 Root causes

**Copy.** Section 19 clicked the Copy control at a rectangle measured before the inspector
scrolled. The row sat outside the visible inspector area, so `document.elementFromPoint` at that
point returned nothing and the click never reached the button. Two further gaps made a real
failure invisible: `navigator.clipboard.writeText` inside WebView2 depends on document focus and
can reject, and `handleCopy` returned silently on failure, so the label never showed anything.
The old probe therefore saw a real render, a "trusted" CDP click at a wrong point, and no state
change.

**Selection.** No defect was found in the selection pipeline. The blocker was input delivery:
another foreground window covered KRYTH, so `SetForegroundWindow` from the probe process was
refused and OS mouse events landed in the wrong window. Section 19 fell back to page-dispatched
pointer events for that reason.

### 20.2 Files changed

| File | Change |
|---|---|
| `apps/desktop/src-tauri/src/clipboard.rs` | New `clipboard_write_text` command: opens the Windows clipboard with retries, allocates `CF_UNICODETEXT`, writes it, then reads it back and compares before returning success. Rejects empty text. Two unit tests. |
| `apps/desktop/src-tauri/src/lib.rs` | Registers the module and the command. |
| `apps/desktop/src-tauri/Cargo.toml` | Adds the `Win32_System_DataExchange` and `Win32_System_Memory` features of the existing `windows` crate. No new crate. |
| `apps/desktop/src/components/inspectorUtils.ts` | `copyTextResult()`: Tauri command first, then `navigator.clipboard`, then `execCommand`, collecting the real error. `formatSourceLocation()`: builds `path:line:column` and never invents a missing line or column. |
| `apps/desktop/src/components/ElementInspector.tsx` | Uses `copyTextResult`; shows `Copied` only after the write succeeds and `Copy failed` (with the reason as the tooltip) when it fails; the CSS row copies `formatSourceLocation(...)`; feedback resets after 1.6 s. |
| `apps/desktop/src/components/inspectorUtils.test.ts`, `ElementInspector.test.tsx`, `src/browser/visualSelection.test.js` | New regression tests (clipboard success/failure/empty/format, stale resolution, repeated selection, page interaction restored). |
| `benchmarks/ui_quality/physical_acceptance_probe.py` | New real-app probe: Win32 `SendInput` mouse, Windows clipboard read, Notepad paste. |

### 20.3 Copy

Root cause of the old miss: stale rectangle. The probe now scrolls the control into view, re-reads
its rectangle until the point really hits that control, and clicks it with the real cursor.
The write path is the Rust command, which verifies the clipboard by reading it back.

| Element | Control | Expected clipboard | Actual clipboard | Label | Label screenshot | Notepad paste |
|---|---|---|---|---|---|---|
| `#hero-title` | Copy source location | `…/src/Hero.tsx:6:7` | `…/src/Hero.tsx:6:7` | `Copied` | `physical_copy_label_0_jsx.png` | equal |
| `#hero-badge` | Copy source location | `…/src/Hero.tsx:9:7` | `…/src/Hero.tsx:9:7` | `Copied` | `physical_copy_label_1_jsx.png` | equal |
| `#hero-badge` | Copy CSS source `.kryth_Hero-module__badge` | `…/src/Hero.module.css:16:1` | `…/src/Hero.module.css:16:1` | `Copied` | `physical_copy_label_1_css1.png` | equal |
| `#external-title` | Copy CSS source `.responsive-title` | `…/src/theme.css:18:1` | `…/src/theme.css:18:1` | `Copied` | `physical_copy_label_2_css0.png` | equal |
| `#tailwind-button` | Copy source location | `…/src/App.tsx:15:9` | `…/src/App.tsx:15:9` | `Copied` | `physical_copy_label_3_jsx.png` | equal |

The clipboard was read with the Win32 clipboard API in the probe process, and each value was then
pasted with Ctrl+V into a separate `notepad.exe` process and saved; the saved file was compared.
All five values matched exactly. The product formats a full absolute path, so the full path is
what was checked.

The label is also proven in pixels: the five `physical_copy_label_*.png` files are clipped
screenshots of the app's own renderer taken while the probe had just confirmed that the control
read `Copied`. Each one shows the blue `Copied` text next to the source-location or CSS-source
row. The label value recorded for that capture is `Copied` in every case.

Regression tests cover the failure paths that the live app cannot be forced into on demand:
`Copy failed` is shown and `Copied` is not when the clipboard rejects, empty text is refused, and
a missing or invalid line/column is not invented.

### 20.4 Physical mouse selection

Method: the app window is raised with `SetWindowPos(HWND_TOPMOST)` (Windows refuses
`SetForegroundWindow` from a background process), and every hover and click is a real
`SendInput` `MOUSEEVENTF_MOVE|ABSOLUTE` + `LEFTDOWN` + `LEFTUP`. The cursor is moved in short
steps: a single absolute jump produces no `pointermove` inside WebView2, while a short sequence of
small moves does (measured). Client-to-screen mapping uses the webview HWND corner at scale 1.0; a
measured calibration of the same mapping returned origin (135.5, 57.2) and scale 0.9999 for the
HWND rect (135, 57). The cursor and the topmost flag are restored when the run ends.

| Check | Result |
|---|---|
| Physical click on `Select` | `visualMode` false to true; page `installed: true`, `listenerCount: 5` |
| `#hero-title` hover then click | `hoverTag: h1`, `hoverVisible: true`, selected `hero-title`, overlay `40.8/40.8 250.4x78` |
| `#hero-badge` hover then click | `hoverTag: span`, selected `hero-badge`, overlay `126.8` top, height `22` |
| `#external-title` hover then click | `hoverTag: h3`, selected `external-title` |
| `#tailwind-button` hover then click | `hoverTag: button`, selected `tailwind-button`, overlay `24/209.35 134.4x36` |
| Overlay does not block the click | The click reached the page and selected the element every time |
| Repeated selection | Selecting `#hero-badge` after `#tailwind-button` replaced the inspector payload |
| Refresh | Kept the selection |
| Clear | Selected element `null`, page overlay hidden |
| Pause / Resume | `browserPaused` false to true to false through the toolbar control |
| Normal page interaction after selection | Selecting off, one physical click on the button: page counter `Clicks: 0` to `Clicks: 1` |
| Media query at 390 x 844 | Page `font-size: 15px`; row `.external-card h3, .responsive-title` `VERIFIED` `theme.css:28:3` |
| Open | Editor tab `…/src/theme.css`, line 18 text `.responsive-title {` |
| Reselect after Open | `#hero-title` selected again with a real click after returning to the browser view |
| End state | `visualMode: false`, `selected: null` — the probe turns Selecting off when it ends |
| Camera / unrelated UI | None appeared |

### 20.5 Source resolution in the same run (regression)

| Element | Rows reported |
|---|---|
| `#hero-title` | `.responsive-title` → `theme.css:18:1`, media list → `theme.css:28:3`, `.kryth_Hero-module__title` → `Hero.module.css:10:1`, preflight `6:1`, `76:1`, `280:1` — all `VERIFIED`, `authored` / `tailwind-preflight` |
| `#hero-badge` | `.kryth_Hero-module__badge` → `Hero.module.css:16:1` `VERIFIED`, preflight `6:1` |
| `#external-title` | `.external-card h3` → `theme.css:13:1`, `.responsive-title` → `theme.css:18:1`, media list → `theme.css:28:3` `VERIFIED` |
| `#tailwind-button` | preflight `6:1`, `167:1`, `188:1`, `343:1` `VERIFIED`; the eight utilities stayed `UNAVAILABLE` (`tailwind-generated`), not upgraded |

JSX annotation for `#hero-title` is `Hero.tsx:6:7`, matching the acceptance table.

The fixture workspace must be open for authored CSS to verify (`workspace_read_file` checks the
root). The probe sets `cwd` to `apps/desktop` through the app store, which is the same state the
folder picker writes, and proves it by reading `fixtures/source_mapping/src/theme.css`.

### 20.6 Automated checks

| Check | Command | Result |
|---|---|---|
| Rust build | `cargo build` | PASS |
| Clipboard unit tests | `cargo test --lib clipboard` | PASS - 2 tests (real clipboard write + read-back, empty text rejected) |
| Rust library tests | `cargo test --lib` | 79 passed, 1 failed: `bridge::tests::live_python_sidecar_auth_streaming_disconnect_and_reconnect` - `python` is not on `PATH` in this shell (`program not found`). Unrelated to this change and not caused by it |
| Frontend tests | `npx vitest run` | PASS - 287 tests |
| Element inspector / utils | `npx vitest run src/components/inspectorUtils.test.ts src/components/ElementInspector.test.tsx` | PASS - 37 tests |
| Visual selection | `npx vitest run src/browser/visualSelection.test.js` | PASS - 32 tests |
| TypeScript | `npx tsc -b` | PASS - no errors in this run (the Computer Use errors recorded in section 19 no longer reproduce) |
| Physical acceptance probe | `.venv/Scripts/python.exe benchmarks/ui_quality/physical_acceptance_probe.py --name physical` | PASS - `problems: []` |

### 20.7 Limitations

- The `Copy failed` path is covered by unit tests only; the running app could not be made to fail
  a clipboard write on demand.
- The acceptance run used the development fixture on `http://127.0.0.1:5199/`. The production
  preview was not re-run in this section.
- The app window was made topmost for the duration of the physical run, then restored, and the
  cursor position was restored too.
- The window must stay uncovered and the machine unlocked during the run; the probe holds no
  input lock.

### 20.8 Verdict

- **Implemented:** native clipboard command with read-back, truthful copy feedback, precise
  source-location formatting.
- **Automated-test verified:** clipboard success/failure/empty/invalid, repeated selection,
  interaction restored, Rust clipboard round trip.
- **Real desktop application verified:** hover, click, selection, overlay, inspector update,
  Refresh, Clear, Pause/Resume, Open, media query, and normal page interaction.
- **Independently verified:** the Windows clipboard matched the expected source location for five
  copies (read through the Windows clipboard API and pasted into Notepad), and every selection was
  produced by real OS mouse input.
- **Final decision: PASS.**
