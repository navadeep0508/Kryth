# Phase 3.0 — Responsive and multi-case visual validation

All screenshots in this directory are real PNG captures made by the running
KRYTH desktop app (Tauri 2 + WebView2) through its own `browser_open` /
`browser_action` commands. No image is generated, stubbed or simulated. Each
capture reads `window.innerWidth` / `window.innerHeight` back from the live page
before taking the picture, and the PNG size is checked against
`css_viewport × DPR`.

- DPR in every capture: **1.25**.
- Desktop: 1440×900 CSS → 1800×1125 px.
- Tablet: 768×1024 CSS → 960×1280 px.
- Mobile: 390×844 CSS → 487×1055 px (390 × 1.25 = 487.5, the browser rounds to
  487; the live CSS viewport is verified as 390×844, the PNG size alone is not
  used as proof).

The mobile pane is requested as 389 px because the child webview rounds a
fractional pane up by 1 CSS px at DPR 1.25; the live value is read back and must
be 390 before the capture is accepted.

## Capture matrix (9 case × viewport combinations)

| Case | Pass | Viewport | CSS (verified) | PNG | Bytes | Page | Audits |
| --- | --- | --- | --- | --- | --- | --- | --- |
| saas_landing | pre | desktop | 1440×900 | 1800×1125 | 83,499 | 1440×900 | 0 violations |
| saas_landing | pre | tablet | 768×1024 | 960×1280 | 79,990 | 753×1142 | 0 violations |
| saas_landing | pre | mobile | 390×844 | 487×1055 | 57,737 | 374×1255 | 0 violations |
| saas_landing | post | desktop | 1440×900 | 1800×1125 | 83,499 | 1440×900 | 0 violations |
| saas_landing | post | tablet | 768×1024 | 960×1280 | 80,033 | 753×1142 | 0 violations |
| saas_landing | post | mobile | 390×844 | 487×1055 | 60,029 | 374×1255 | 0 violations |
| devtool_dashboard | baseline | desktop | 1440×900 | 1800×1125 | 94,777 | 1440×900 | 11 contrast |
| devtool_dashboard | baseline | tablet | 768×1024 | 960×1280 | 63,292 | 768×1024 | 10 contrast, 1 spacing |
| devtool_dashboard | baseline | mobile | 390×844 | 487×1055 | 30,209 | 390×844 | 10 contrast, 1 spacing |
| devtool_dashboard | refined | desktop | 1440×900 | 1800×1125 | 90,083 | 1440×900 | 6 contrast |
| devtool_dashboard | refined | tablet | 768×1024 | 960×1280 | 62,676 | 768×1024 | 6 contrast, 1 spacing |
| devtool_dashboard | refined | mobile | 390×844 | 487×1055 | 38,914 | 390×844 | 6 contrast, 1 spacing |
| dev_portfolio | baseline | desktop | 1440×900 | 1800×1125 | 107,922 | 1425×4733 | 54 type, 53 contrast, 19 spacing |
| dev_portfolio | baseline | tablet | 768×1024 | 960×1280 | 74,384 | 1073×5388 | 53 type, 52 contrast, 20 spacing, overflow |
| dev_portfolio | baseline | mobile | 390×844 | 487×1055 | 61,782 | 637×6448 | 51 type, 52 contrast, 20 spacing, overflow |
| dev_portfolio | refined | desktop | 1440×900 | 1800×1125 | 107,922 | 1425×4733 | 54 type, 53 contrast |
| dev_portfolio | refined | tablet | 768×1024 | 960×1280 | 73,632 | 753×5388 | 53 type, 49 contrast |
| dev_portfolio | refined | mobile | 390×844 | 487×1055 | 61,213 | 374×6448 | 51 type, 49 contrast |

"Page" is `document.scrollWidth × scrollHeight`. Computed-style extraction
succeeded in every run (no parse issues, no missing payloads). The DOM audit
payload was returned in every run.

Per-run files: `<case>_<pass>_<viewport>.png`, `_computed_styles.json`,
`_typography_audit.json`, `_evidence.json`, plus one `<case>_<pass>_viewports.json`
summary. Sources live in `benchmarks/ui_quality/refined/saas_landing.html` and
`benchmarks/ui_quality/cases/<case>/{generated,refined}.html`.

## Case A — saas_landing (2.9 refined page)

Source hashes: `refined/saas_landing.html` = `6ad64fbecfa5565f…` (post-fix). The
pre-pass file differed only by the missing `color-scheme` declaration and was
overwritten in place, so its old hash is not recorded.

Result of validation: the page needed **one** correction.

- **Defect found:** at 768 and 390 the browser scrollbar rendered as a light
  strip against the dark page (visible in the pre captures). Fixed with
  `color-scheme: dark` on `:root`.
- **Evidence of the fix:** tablet PNG changed 79,990 → 80,033 bytes, mobile
  59,737 → 60,029 bytes; desktop PNG is byte-identical (`147713e6…`) because
  that viewport has no scrollbar. The post tablets/mobile captures show a dark
  scrollbar.
- No overflow at any viewport (`scrollWidth` ≤ viewport), 0 typography
  violations, 0 spacing findings, 0 contrast findings in both passes.
- Type sizes across viewports: 14 / 16 / 20 + one display heading (40 at
  desktop, 32 at ≤768). Both display sizes are on `KRYTH_DISPLAY_SCALE_PX`.

Not validated: the 768 px breakpoint was rendered (single column) and is
correct, but no viewport between 391 and 767 was captured.

### Remaining 2.9 items (Task 3)

1. **Uneven card copy lines** — at 1440 the three cards wrap 2/2/1 lines; at
   390 all are 2; at 768 all are 1. Card heights are equal. Not changed: the
   only fix would be to rewrite product copy.
2. **Empty hero right half** — at 1440 the hero block is 720 px wide inside a
   1120 px container. Measured, intentional (left-aligned reading order), and
   not present at 768/390 where the column fills the width. Left as is.
3. **Monospace fallback** — measured in the live page by comparing the rendered
   width of `"JetBrains Mono"` (344.54 px) with a definitely missing font
   (344.54 px) and with `monospace` (307.90 px). JetBrains Mono is **not
   installed**, so the labels fall back to the stack's last entry. They render
   monospaced in the captures (Consolas metrics), so this is a documented
   fallback, not a broken layout. Inter is also not installed; the page renders
   in the system UI face.
4. **Placeholder `href="#"` links** — both CTAs still point to `#`. No
   destination was invented.

## Case B — devtool_dashboard (generated by the configured model)

Model: `nvidia/nemotron-3.5-super-vl-120b-a12b` via the user's KRYTH config
(NVIDIA endpoint). Generation: 28,142 chars of HTML, 233 s, one non-streamed
call. Source hashes: generated `db4a342646e16304…`, refined `0d71298142e0be46…`.

The page has no typography violations (all sizes are KRYTH tokens) but four real
defects appeared in the live render:

1. **Shell layout broken.** `div.dashboard` was a row flex container holding
   `aside` + `header` + `main`, so the top bar became a narrow column and the
   main area was pushed right. Desktop: top bar squeezed (brand wrapped over the
   search field), content starting at x≈907 with ~540 px of empty canvas.
   Tablet: ~310 px empty column at the left.
2. **Duplicate brand** in the top bar while the sidebar already shows it.
3. **Search field overlap.** A floating `.input-label` sat on top of the
   input's placeholder, printing two overlapping strings
   ("Search services" + "Search services, deployments…").
4. **Off-canvas squeeze / horizontal scroll at 390.** The page had a horizontal
   scrollbar and the content was squeezed into a ~130 px column.

Refinement (5 CSS/HTML changes, no redesign):

- Wrap top bar + main in `.shell` (flex column, `flex:1`, `min-width:0`) →
  content spans the full width at all three viewports.
- Hide `.topbar-brand` at ≥901 px (brand stays in the sidebar).
- `--ds-text-muted` `#8b97a8` → `#a7b2c2`, `--ds-text-dim` `#5b6778` → `#8b97a8`
  (measured 3.66:1 → 8.03:1 and 5.75:1 → 6.36:1).
- `.input-label { display:none }` (the input keeps `aria-label`).
- Tables scroll inside their widget (`.deploys-table{min-width:480px}`,
  `.widget-body{overflow-x:auto}`) and `.main` clips its own x axis.

Before/after: horizontal overflow none in either pass at 1440/768 (the page
uses `height:100vh` with an internal scroller), content alignment fixed, search
field clean. Contrast findings 11 → 6, 10 → 6, 10 → 6; the remaining 6 are
evaluator artefacts (see below).

Remaining: one `spacing-off-grid` finding (`margin -1px`) that survives; it
comes from a negative margin used for border alignment and was not changed.

## Case C — dev_portfolio (generated by the configured model)

Generation: 24,074 chars (the second run overwrote the first; see "Failures").
Source hashes: generated `c9e81f4aba25b574…`, refined `cb4dc450e50bdcef…`.

Baseline defects confirmed in the live page:

1. **Horizontal overflow at 768 and 390.** `document.scrollWidth` was 1073 at
   768 and 637 at 390. Cause: the closed off-canvas menu (`.nav-menu`,
   `position:fixed`, `transform:translateX(100%)`) added scrollable width.
2. **20 off-grid spacing values** (12.8 px padding, 9.6 px toggle padding).
3. **Typography:** 51–54 sizes outside the KRYTH token scale — an editorial
   scale (88 px display H1, 56 px H2, 21.6 px H3, 18 px body, 13.6 px meta).

Refinement:

- `.nav-menu:not(.open) { display:none }` at ≤900 px → `scrollWidth` 1073 → 753
  at tablet and 637 → 374 at mobile. The horizontal scrollbar is gone because
  the page no longer overflows, not because scrolling was hidden.
- `.tech-tag` padding `0.45rem 0.8rem` → `4px 12px`; `.nav-toggle` padding
  `0.6rem` → `8px`. Off-grid findings 19–20 → 0.
- Contrast: no colour changed. All flagged pairs were verified by compositing
  the real page background: `#8a6d3b` on `#fafaf9` = 4.64:1, `#b45309` = 4.81:1,
  `#57534e` = 7.30:1 — all pass AA. The 49–53 findings are tool artefacts.

**Deliberately not changed:** the editorial type scale. Shrinking the 88 px
headline to fit a UI token would damage the design to satisfy an evaluator, so
the type findings stay open and are reported as a real deviation from the
KRYTH UI scale (see "Remaining defects").

## Evaluator limitation found (affects B and C)

`evaluate_contrast` compares the element's foreground with its own
`background-color`. When that value is transparent or semi-transparent it treats
it literally:

- `rgba(0, 0, 0, 0)` on a cream page → reported 1.06:1 (real ≈ 15:1).
- `rgba(34, 197, 94, 0.15)` badge tint → reported 1.00:1 (real 6.53:1 after
  compositing over `#0b1120`).
- `rgba(99, 102, 241, 0.15)` pill tint → reported 3.83:1 (real 12.58:1).

So every remaining contrast finding in cases B and C is a false positive. This
is recorded, not silently dropped: no contrast value was changed to make the
counter go down except the two Case B tokens that were genuinely below AA.

## Remaining defects (not fixed in this phase)

1. Case C typography: 51–54 sizes off the KRYTH UI token scale, including an
   88 px H1 that is not on `KRYTH_DISPLAY_SCALE_PX` (max 64). This is a real
   deviation from the project scale; it was left because fixing it means
   redesigning the editorial scale.
2. Case C at 390: the 88 px H1 wraps to 4 lines and the deck follows with a
   small gap; it is legible but tight. Not changed without a design decision.
3. Case B: one negative-margin spacing finding; the 768 px layout uses a single
   column of full-width widgets (works, but sparse).
4. Case A: uneven card copy wrapping; hero right half empty at 1440; `href="#"`
   CTAs; Inter and JetBrains Mono are not installed (system fallbacks render).
5. Open navigation drawers were never captured: every capture is the closed
   state. Drawer open/close is only covered by the DOM inspection, not a
   screenshot.

## Failures and blockers

1. **Generation budget.** The first generation run used the client's default
   budget (24k) and returned **0 characters**: this model spends its whole
   budget on reasoning tokens. Recorded in
   `cases/devtool_dashboard/generation.json`. A 40k budget returns a full page.
   The benchmark generator now requests 40k and documents why.
2. **Race between generation and capture (corrected).** The second
   `dev_portfolio` generation finished while the first capture batch was
   running, so the first desktop PNG showed a different page than the tablet and
   mobile PNGs. All three baseline PNGs were re-captured from one file, and
   `capture_case.py` now records `html_sha256` and `html_bytes` with every pass.
3. **Not verified:** viewport widths between 391 and 767; landscape mobile;
   keyboard-only operation; drawer-open screenshots.

## Reproduce

```bash
# 1. Start the desktop app with the WebView2 debug port
WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333 \
  ./target/debug/kryth-desktop.exe        # plus `npm run dev` for the UI bundle

# 2. Generate the two model cases (needs the KRYTH provider config)
rtk python benchmarks/ui_quality/generate_case.py --case devtool_dashboard
rtk python benchmarks/ui_quality/generate_case.py --case dev_portfolio

# 3. Capture one case at all three viewports
rtk python benchmarks/ui_quality/capture_case.py --case saas_landing --pass refined \
  --html benchmarks/ui_quality/refined/saas_landing.html \
  --out-dir benchmarks/ui_quality/evidence/phase30/saas_landing

# 4. Token-aware audit of one computed-style payload
rtk python benchmarks/ui_quality/audit_page.py \
  --styles benchmarks/ui_quality/evidence/phase30/saas_landing/saas_landing_post_desktop_computed_styles.json \
  --out /tmp/audit.json
```

No numerical quality score is reported. The criteria are: real capture with a
verified CSS viewport, token-aware typography audit, 4 px spacing audit, WCAG AA
contrast on composited backgrounds, and measured horizontal overflow.
