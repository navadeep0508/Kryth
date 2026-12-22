# Phase 4.0.4 — Visual-to-Source Mapping Research & Prototype

Status: **research complete, prototype implemented and verified on the real
WebView2 for the annotated fixture.** Automatic source patching was not built.

## 1. Architecture findings

| Question | Finding |
| --- | --- |
| How WebView2 loads project pages | The existing child WebView2 navigates to any URL, or to a local server. The app's workspace is separate from the page's origin. |
| Vite or other dev server | Both are possible. The fixture uses Vite 8 with `@vitejs/plugin-react`, Tailwind 3 and CSS modules. A static page works too. |
| Source maps in the embedded browser | The desktop UI's Vite source maps cover the app shell, not the embedded page. The page's own maps are not exposed to the app. |
| React component metadata | React 19 with the Vite React plugin emits `jsxDEV` calls with `fileName`, `lineNumber` and `columnNumber`. The fiber keeps them as `_debugSource`. This is dev-only and React+Vite-specific. |
| CSS source locations | Vite injects dev CSS into `<style data-vite-dev-id="/abs/file.css">`. That gives the file. The CSSOM gives no rule offsets, so a line is inferred by text search. CSS modules and Tailwind are generated output, not the authored declaration. |
| CDP domains | `DOM.getDocument` and `DOM.querySelector` work through the existing bridge. `CSS.getMatchedStylesForNode` needs a node id and returns rule ranges, but resolving a rule to a source URL needs `CSS.styleSheetAdded`, and the current bridge collects no CDP events. `Debugger`/`Runtime` would need script events and source maps. Cross-origin sheets also block the CSSOM. |

No project dependency on Babel exists (`@babel/core` is absent), so automatic
JSX annotations use the TypeScript parser instead.

## 2. Strategy comparison

| Strategy | Framework | File accuracy | Line accuracy | CSS declaration | Overhead | Production | Cross-origin | Maintenance |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. CDP `DOM`/`CSS`/`Debugger` | independent | not achieved with the current bridge | not achieved | not achieved (no stylesheet headers, no events) | low calls | works in production | CSSOM blocked for cross-origin sheets | high |
| B. Vite module metadata | Vite only | verified for dev CSS (`data-vite-dev-id`) | inferred by text search | file only; no authored line for modules/Tailwind | low | dev only | not applicable | low |
| C. React `_debugSource` | React + Vite dev | verified (absolute path) | verified (JSX start) | not applicable | small; dev transform already present | absent (no dev metadata) | not applicable | medium |
| D. Explicit JSX annotations | JSX + Vite dev | verified | verified, plus column | not applicable | one attribute per element; dev-only transform | absent; production build contains no attribute (verified) | not applicable | medium |
| E. CSS source mapping | Vite only | verified for plain CSS | inferred, and unavailable for modules/Tailwind | partial | low | dev only | blocked | medium |

Strategy D was prototyped. Strategy C is confirmed present as a fallback on this
stack, but it depends on React's dev runtime and gives no CSS information.
Strategy A does not reach a source file through the existing bridge.

## 3. Prototype

- **Dev-only annotation plugin** (`apps/desktop/fixtures/source_mapping/kryth-source-plugin.mjs`):
  a Vite `apply: 'serve'` plugin parses TSX with the TypeScript compiler and
  inserts `data-kryth-source="<absolute file>:<line>:<column>"` on every JSX
  element. No Babel needed. A production build of the fixture was run and the
  output contains no annotation attribute.
- **Page extraction** (`visual_selection.js`): reports
  - `source` (nearest annotation, with `distance`/`exact` and its tag),
  - `fiber_source` (`_debugSource`, when present),
  - `component` (nearest function component from the fiber),
  - `css_sources` (matching rules: Vite file, selector, media condition, line
    confidence).
  Malformed or missing annotations return `null`; nothing is guessed.
- **Rust verifier** (`browser_verify_source`): resolves the reported path inside
  the opened workspace, rejects paths outside it, reads the file, checks the
  line is in range and that the opening tag appears within ±2 lines. Returns
  `verified`, `ambiguous` or `unavailable` with the real line text.
- **Inspector**: a read-only **Source** section shows the status
  (`verified` / `partial` / `ambiguous` / `unavailable`), component name,
  `file:line:column`, a copy action, the checked line, and matching CSS files.
  There is no Apply or patch action. Preview editing is unchanged.

Confidence rules: an annotation alone is `partial`; only a matching workspace
check is `verified`; a nearest-ancestor annotation or failed check is
`ambiguous`; no metadata is `unavailable`.

## 4. Real WebView2 results

Real Win32 mouse selection in the running debug app, workspace set to the
repository, page `http://127.0.0.1:5199/`. The inspector reported **verified**
for every target below, and the probe compared each location with the file.

| Target | File:line:col | Check | Screenshot |
| --- | --- | --- | --- |
| React heading `#hero-title` | `Hero.tsx:6:7` | `<h1` at line 6 | `source_heading_app.png` |
| Nested component `#nested-strong` | `Hero.tsx:20:14` | `<strong` at line 20 | `source_nested_app.png` |
| Tailwind button `#tailwind-button` | `App.tsx:15:9` | `<button` at line 15 | `source_tailwind_app.png` |
| CSS module `#hero-badge` | `Hero.tsx:9:7` | `<span` at line 9 | `source_css_module_app.png` |
| Inline CSS variable `#inline-style` | `App.tsx:35:9` | `<p` at line 35 | `source_css_variable_app.png` |
| Media-query element `#external-title` | `App.tsx:32:9` | `<h3` at line 32 | `source_media_query_app.png` |
| Image `#fixture-image` | `App.tsx:22:9` | `<img` at line 22 | `source_image_app.png` |

- **Media query**: at 390 × 844 the computed font size of `#external-title`
  became 15px. The theme rule has `media: "(max-width: 600px)"`. The probe
  originally capped collected CSS rules at 6 and missed the media rule; the cap
  is now 12. This was changed after the last full run, so the media-rule field
  is not re-verified in the final artifact.
- **CSS modules**: the matching rule is reported as `css-module` with
  `line_confidence: "unavailable"`, because the hashed selector only exists in
  generated CSS.
- **Tailwind**: the JSX location is verified. The matching utilities point at
  the generated `index.css`, not the `className`; this is reported as
  `generated-css`.
- **Container target**: the probe's `#external-card` click landed on the inner
  `<p>` (the container center is covered). The reported mapping was correct for
  the selected element (`App.tsx:35:9`). The probe now compares against the
  selected tag, not the requested container tag.
- **Page without React** (`select.html`): installed and selected; `source` and
  `fiber_source` were `null`; the inspector showed `unavailable`. Screenshot
  `source_static_page_app.png`.
- **Tab switch**: a new browser tab cleared the inspector and the Source
  section. Screenshot `source_new_tab_app.png`.

Screenshots `source_heading_app.png` and `source_media_390_app.png` were
reviewed: the Source section shows `VERIFIED JSX annotation`, the component
(`<Hero />`, `<App />`), the path, "Opening <h1> found at line 6." and the
matching CSS file/line/confidence.

### Environment regression during the final rerun

After the last full pass, the Python sidecar began to exit with code 1 and the
app timed out waiting for `/health`. With the bridge down, the app shell did not
show the Browser Preview tab, so the final probe rerun stopped at
`the Browser Preview tab never appeared`. This is an app-side environment
regression, not a mapping failure: the same binary and workspace had produced
the verified results above. The final `source_mapping_report.json` records that
aborted rerun; the results table and screenshots come from the last complete
run.

## 5. Tests and checks

- `npm run type-check`: exit 0.
- Vitest: **100 passed** across 9 files, including 11 `sourceMapping` tests,
  3 new inspector source tests and 5 new extraction tests.
- `cargo test --offline`: **72 passed**, including the verifier test
  (verified / ambiguous / out-of-range / missing / path escape).
- `cargo build --offline`: exit 0.
- Fixture production build: exit 0, and `data-kryth-source` is absent from the
  output.

## 6. Performance and limitations

- Annotation cost is one attribute per JSX element plus a parse/insert pass in
  the dev transform. The probe records click-to-selection latency per target.
  The last complete artifact was overwritten by the aborted rerun, so latency
  and extraction microbenchmark numbers are not in the final JSON. The
  microbenchmark calls also returned no value through `browser_action`; this
  needs a follow-up.
- Annotations exist only in dev, only for JSX, and only when the plugin is
  enabled. Non-React pages return `unavailable` by design.
- The path is absolute. The verifier rejects anything outside the open
  workspace, so a project that is not the open workspace shows `unavailable`.
- CSS authored lines are not recovered for CSS modules or Tailwind. CDP could
  recover rule ranges, but the bridge would first need to collect
  `CSS.styleSheetAdded` events.
- `_debugSource` works here but is React-dev specific and gives no column
  guarantee; the annotation is the primary source.
- No source apply, patch, diff or approval exists in this phase.

## 7. Recommendation

Adopt explicit dev annotations (strategy D) as the primary JSX mapping, with
`_debugSource` as a fallback, and keep the workspace verifier as the only path
to `verified`. Next, add event collection to the CDP bridge (`CSS.styleSheetAdded`,
`Debugger.scriptParsed`) to recover authored CSS lines and source-mapped files;
until then, CSS stays `partial`. Do not add Apply until a verified mapping also
passes a diff/approval gate. Fix the sidecar `/health` regression before the
next real-app gate.

## 8. Evidence files

`source_mapping_report.json` (the aborted final rerun), 12 screenshots
(`source_*_app.png`), and the fixture at
`apps/desktop/fixtures/source_mapping/`.

Reproduce:

```bash
cd apps/desktop && rtk npx vite --config fixtures/source_mapping/vite.config.mjs
cd apps/desktop/src-tauri && cargo build --offline
WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
  ./target/debug/kryth-desktop.exe
rtk python benchmarks/ui_quality/source_mapping_probe.py
```
