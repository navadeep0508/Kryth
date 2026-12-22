# Phase 3.1 — Visual evaluation and benchmark reliability

This phase hardens the Phase 2.9/3.0 pipeline. It does not redesign it. All
screenshots here are real PNGs from the running KRYTH desktop app (Tauri 2 +
WebView2, DPR 1.25) taken through the app's own `browser_open` /
`browser_action` commands. No image is generated or simulated. Every capture
reads `window.innerWidth`/`innerHeight` back from the live page before it
takes the picture.

## 1. Contrast evaluation now composites alpha

`agent/harness/visual_quality.py` gained:

| Function | Purpose |
| --- | --- |
| `composite_over(fg, bg)` | Source-over blend of one RGBA layer on an opaque layer. |
| `parse_background_layer(css)` | One background layer where `transparent` is a valid zero-alpha value (not "unparseable"). |
| `resolve_effective_background(layers, images)` | Composites the ancestor stack outermost-first down to the white canvas. Returns `resolved` or `unsupported` with a reason. |
| `evaluate_contrast_result(...)` | Returns an explicit status: `pass`, `fail`, `unsupported`, `no-data`, plus the measured ratio. |
| `evaluate_contrast(...)` | Maps that status to a finding. |

Behaviour rules:

- Foreground alpha is composited over the resolved background before the
  ratio is measured.
- The background stack comes from the live DOM: `build_computed_styles_script`
  now records `background_stack` (ancestor `background-color`s from `<html>`
  down to the parent) and `background_image_stack` for every element.
- Gradient, `url()`, `image-set()`, `cross-fade()`, `element()` and `paint()`
  backgrounds return `contrast-unsupported` with **no** ratio. The element is
  not marked as passing.
- A colour that cannot be resolved returns `contrast-unsupported` (message:
  "Contrast not evaluated: … No ratio is reported").
- `no-data` (no background field at all, e.g. a legacy payload) returns `None`
  so missing data is not reported as a defect or as a pass.
- Nothing is silently dropped: `contrast-unsupported` findings are counted
  separately in every audit (`unsupported_contrast`).

### Regression tests (Phase 3.0 false positives)

`tests/test_contrast_compositing.py` (20 tests) covers the real examples:

- `#57534e` on `rgba(0,0,0,0)` over `#fafaf9` → 7.30:1 (was 1.06:1).
- `#8a6d3b` on cream → 4.64:1, now passes AA.
- `rgba(34,197,94,0.15)` badge tint over `#0b1120` → measured, passes (was 1.00:1).
- Two nested tints (`rgba(99,102,241,0.15)` over `rgba(255,255,255,0.08)` over
  `#0b1120`) → composited, passes.
- A gradient background → `contrast-unsupported`, and the message contains no
  ratio.
- White text over a fully transparent stack → `contrast-fail` at 1.00:1
  against the white canvas (a transparent element no longer silently passes).
- `transparent` foreground → `contrast-unsupported` warning.

### Measured effect on the three refined pages (new captures, 7 viewports each)

| Case | Contrast before (Phase 3.0, own-bg only) | Contrast now (composited) |
| --- | --- | --- |
| saas_landing | 0 findings | 0 fail, 0 unverifiable, **28 unsupported** per viewport (hero `radial-gradient`) |
| devtool_dashboard | 6 / 6 / 6 fails | **1 genuine fail** at every viewport: `#ef4444` on composited `#2d1925` = **4.37:1** (needs 4.5:1) |
| dev_portfolio | 49–53 fails | **0 fails** — every one was an alpha false positive |

Case A's 28 unsupported findings are the honest answer for text over the hero
gradient: there is no single effective colour there, so no ratio is invented.
Case B's single remaining failure is real and is reported below.

## 2. Generation output is validated before it is accepted

New `benchmarks/ui_quality/generation_guard.py` + reworked `generate_case.py`:

- Every attempt gets its own directory:
  `cases/<case>/generation/<run-id>/` with `raw_response.txt`,
  `generated.html` (only if valid) and `attempt.json`.
- `validate_html` returns a named status and problems:
  `empty` (0 characters), `budget-exhausted` (provider `finish_reason` in
  `length`/`max_tokens`/`max_output_tokens`/`content_filter`), `truncated`
  (no `</body></html>`, or more block tags opened than closed),
  `invalid-document` (no `<html>`/`<body>`), `missing-content` (fewer than 200
  visible characters or a required marker absent), `ok`.
- Retries: `--attempts` (default 2). Each failure is recorded; the first valid
  answer is written to `cases/<case>/generated.html` through a temp file.
- A failed run writes `generation.json` with `status: "failed"`,
  `generated_html_written: false`, every attempt's problems, and exits 1. It
  never leaves a half-written `generated.html`.
- HTML is written as UTF-8 **bytes**, so the recorded SHA-256 is the hash of the
  file on disk (Windows text mode would rewrite line endings).
- Provider, model and endpoint are unchanged (`load_config`, same NVIDIA model,
  40k output budget).
- Tests: `tests/test_generation_guard.py` (13 tests) covers empty, whitespace,
  budget exhaustion, truncation, unclosed markup, fragment-only output, missing
  content, missing required markup, retry-then-success and retry exhaustion
  (asserting `generated.html` is absent).

No model call was made in this phase, so no existing case HTML was replaced.

## 3. Artifact isolation

New `benchmarks/ui_quality/run_isolation.py`:

- `allocate_run_dir(root, case, pass)` creates
  `…/phase31/<kind>/<case>/<pass>/<timestamp>-<uuid8>/`; it never reuses a
  directory.
- `CaseLock` takes an atomic `O_CREAT|O_EXCL` lock per case+pass, so a second
  run on the same case fails with `ConcurrentRunError` instead of overwriting
  screenshots. Generation (`case/generation`) and capture
  (`case/refined`) hold separate locks.
- `assert_not_frozen` refuses any write under `baseline/`, `phase30/` or
  `frozen/`. `capture_case.py` and `responsive_probe.py` also reject
  `--out-dir` values inside frozen evidence.
- `verify_html_unchanged` re-hashes the HTML after the last capture. A changed
  file fails the run with `html-changed` and the manifest is marked incomplete,
  so a mixed evidence set cannot look valid.

Each run writes `capture_manifest.json` with: case ID, run ID, pass, generation
ID and model (from `cases/<case>/generation.json`), HTML path, HTML SHA-256 and
byte size **before and after** the capture, `html_unchanged`, capture timestamp,
and per viewport the CSS viewport, DPR, screenshot path, screenshot SHA-256 and
byte size, PNG dimensions, capture timestamp and `ok`.

All three Phase 3.1 capture runs finished with `html_unchanged: true` and
`complete: true`.

## 4. Responsive and interaction evidence

`responsive_probe.py` opens each page at 390, 430, 480, 640 and 768 CSS px plus
mobile landscape 844×390, reads the viewport back, captures a PNG, measures
overflow, exercises the navigation drawer, probes focus and classifies every
link.

| Case | 390×844 | 430×932 | 480×932 | 640×1024 | 768×1024 | 844×390 |
| --- | --- | --- | --- | --- | --- | --- |
| saas_landing scrollWidth/innerWidth | 374/390 | 414/430 | 465/480 | 625/640 | 753/768 | 829/844 |
| devtool_dashboard | 390/390 | 430/430 | 480/480 | 640/640 | 768/768 | 844/844 |
| dev_portfolio | 374/390 | 414/430 | 465/480 | 625/640 | 753/768 | 829/844 |

- Horizontal overflow: **0** at every tested width, including landscape.
- Drawer: saas_landing has no navigation toggle (desktop nav only) — recorded
  as `no-toggle`, not as a pass. devtool_dashboard and dev_portfolio toggle
  verifiably: `aria-expanded` false→true, the panel enters the viewport, the
  open screenshot differs from the closed screenshot, and a second click
  returns it to the closed state (`verdict: functional` at all 6 viewports for
  both). Verification uses DOM state, not "it looks right".
  A first probe version read the panel immediately after the click, during the
  0.35 s CSS transition, and wrongly reported the dashboard as broken. The
  probe now waits 450 ms and compares on-screen geometry.
- Focus: no page defines any `:focus`/`:focus-visible` rule (CSSOM scan count 0
  at every viewport). Every focusable element accepts focus (`focus_accepted`
  equals the count: 2 / 15 / 7). Whether the UA default ring is visible could
  **not** be verified: see limitations.
- Links (390 px, same at all widths): saas_landing 2 invalid (`href="#"`),
  devtool_dashboard 11 invalid (`href="#"`), dev_portfolio 4 invalid
  (`href="#"` social links) with 5 in-page anchors and 1 `mailto:` that do
  resolve. No destination was invented.

## 5. Remaining defects (verified, not fixed in this phase)

1. **devtool_dashboard contrast**: `#ef4444` on a `#2d1925` tinted badge =
   4.37:1, below AA 4.5:1 for normal text, at every viewport.
2. **devtool_dashboard spacing**: one `margin -1px` (border alignment).
3. **Placeholder links**: 17 `href="#"` links across the three pages.
4. **dev_portfolio typography**: 51–54 sizes off the KRYTH UI scale (editorial
   scale, 88 px H1). Still open by decision: shrinking it to a UI token would
   damage the design.
5. **No author focus styles** on any of the three pages; they rely on the
   browser's default ring.

## 6. Limitations (what this phase did not verify)

1. **Real Tab-key traversal could not be executed.** The CDP session is the
   app shell, not the child browser webview, so `Input.dispatchKeyEvent` cannot
   target the page under test. The app's `press_key` action dispatches a
   synthetic `KeyboardEvent`, which does not run browser focus navigation:
   measured `focus_moved: false` on all three pages. Focus was therefore probed
   with sequential `element.focus({focusVisible: true})` in DOM order. That
   proves which elements accept focus and shows the computed outline, but it is
   not a keyboard traversal.
2. **Focus-visible visibility is unknown, not passing.** In this WebView2
   build `:focus-visible` did not match after a programmatic focus, so the
   indicator state is recorded as `indicator_unknown` for every element instead
   of being called a defect or a pass.
3. **External URLs are not tested.** Any `http(s)` link outside the served page
   is reported `external-unverified`; reachability was not checked.
4. **Gradients stay unsupported by design** (28 findings on Case A). A flat
   ratio for them would be invented.
5. **No new model generation** ran in this phase. Generation hardening is
   proven by unit tests with injected model output, not by a new live page.
6. Drawer behaviour was tested with a programmatic click on the toggle. The
   overlay's own close path was not exercised.
7. Widths above 1440, tablet landscape and print styles were not tested.

## Reproduce

```bash
# Start the app with the WebView2 debug port (plus `npm run dev` for the UI)
cd apps/desktop/src-tauri
WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
  ./target/debug/kryth-desktop.exe

# Responsive + interaction probe (6 viewports, drawer, focus, links)
rtk python benchmarks/ui_quality/responsive_probe.py --case dev_portfolio \
  --pass refined --html benchmarks/ui_quality/cases/dev_portfolio/refined.html

# Capture with isolation + manifest (7 viewports)
rtk python benchmarks/ui_quality/capture_case.py --case dev_portfolio --pass refined \
  --html benchmarks/ui_quality/cases/dev_portfolio/refined.html \
  --viewports desktop,tablet,mobile,w430,w480,w640,landscape

# Generation with validation and retries
rtk python benchmarks/ui_quality/generate_case.py --case dev_portfolio --attempts 2

# Tests
rtk python -m pytest tests/test_contrast_compositing.py tests/test_generation_guard.py \
  tests/test_benchmark_isolation.py tests/test_visual_quality.py \
  tests/test_visual_quality_tokens.py tests/test_visual_capture.py -q
```

Evidence layout: `evidence/phase31/capture/<case>/refined/<run-id>/` and
`evidence/phase31/responsive/<case>/refined/<run-id>/`, each with
`capture_manifest.json` / `<case>_refined_probe.json` and the PNGs. Phase 3.0
evidence in `evidence/phase30/` was not modified.
