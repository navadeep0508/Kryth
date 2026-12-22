# Phase 2.9 — Baseline review (immutable)

Baseline artifacts from Phase 2.8 are not modified. Every number below is read
from them:

| Artifact | Path |
| --- | --- |
| Screenshot | `evidence/phase28/saas_landing_desktop.png` |
| Computed styles (22 elements) | `evidence/phase28/saas_landing_desktop_computed_styles.json` |
| Run record | `evidence/phase28/saas_landing_desktop_evidence.json` |
| Source page | `baseline/saas_landing.html` |

Capture facts: 1440x900 CSS viewport, DPR 1.25, PNG 1800x1125 px, 52,829 bytes,
sha256 `dace63a94d47b26bc78cb53bce837efd5e32ebcc206a3d2d14ec88f9c037d9e1`,
not blank (41,538 sampled pixels, 63 luminance bands).
Validated audit: `evidence/phase29/baseline_typography_audit.json`.

## 1. Typography tokens (the real source of truth)

`apps/desktop/src/styles/tokens.css`, parsed with root font size 16 px:

- sizes: `10, 11, 12, 13, 14, 16, 20` px
- weights: `400, 500, 600, 700`
- leading: `1.25, 1.375, 1.5, 1.625`

This is the **desktop UI scale**. The file defines no heading or display scale.
Pages that use a display heading legitimately need sizes above 20 px, so
`KRYTH_DISPLAY_SCALE_PX = (24, 32, 40, 48, 56, 64)` is used for `h1`/`h2` only.
A display size is accepted only when it is in that set; a heading at any other
size (for example 18.72 px) is still a violation.

### Live sizes vs tokens (root 16 px, tolerance 0.75 px)

| Live px | rem | Occurrences | Verdict |
| --- | --- | --- | --- |
| 40.0 | 2.5 | 1 (`h1`) | intentional heading exception (display 40) |
| 24.0 | 1.5 | 3 (`div.star`, text `★`) | icon glyph, not typography |
| 20.0 | 1.25 | 1 (`.logo` → 20 px token) | token match |
| 18.72 | 1.17 | 3 (`h3`) | **violation** — browser default, never styled |
| 17.6 | 1.1 | 1 (`.sub`) | **violation** — 1.1rem, not on the scale |
| 16.0 | 1.0 | 12 | token match |
| 14.4 | 0.9 | 1 (footer) | token match within tolerance (14 px token) |

Result: **14 token matches, 1 intentional exception, 3 icon glyphs excluded,
4 genuine violations, 1 weight deviation** (logo 800, tokens stop at 700).

The earlier "eight findings" were therefore 4 real defects plus 4 false
positives (three star glyphs counted as type, and the 40 px heading counted as
off-scale). Heading sizes were not reduced anywhere.

## 2. Visual review of the real screenshot

Inspected at native size (1800x1125 px, i.e. 1440x900 CSS).

### Genuine visual defects

1. **Card headings are browser defaults.** All three `h3` compute to 18.72 px
   (`1.17em`, line-height 28.09) with no design intent, only 2.72 px above the
   16 px body. Evidence: `font_size_px` 18.72 on the three `h3` elements.
2. **Card body text has no de-emphasis.** Card paragraphs are `rgb(255,255,255)`
   at 16 px, the same colour as headings and the `h1`. With an 18.72 px heading
   the card hierarchy is nearly flat. (Only `.sub` and the footer use `#888`.)
3. **Lead paragraph is off-scale.** `.sub` is 17.6 px (1.1rem), 1.6 px above the
   body token; a 1.1x step is not a readable hierarchy step and is not a token.
4. **No button hierarchy.** Header "Get Started" and hero "Start Deploying"
   are identical: `background rgb(0,212,255)`, black text, 700 weight, 48 px
   high, 8 px radius. Two primaries compete on one screen; there is no
   secondary style.
5. **A star glyph is used as the feature icon.** Three `div.star` elements
   render `★` at 24 px in accent cyan. It reads as a rating/review mark, not a
   product icon, and it is identical in all three cards.
6. **Two different layout frames.** The hero is its own centered 640 px column
   (`x=400`, text at `x=424`) while the feature grid spans the full 1440 px
   (`x=24`, cards 448 px, content at `x=48.8`) and the nav starts at `x=24`.
   Left edges never line up: 424 vs 48.8 vs 24.
7. **Dead space below the footer.** Footer occupies `y=618.5..688.9` in a 900 px
   viewport, leaving **211 px** of empty canvas below it. The page looks cut off
   rather than ended.
8. **Logo weight 800** is outside the weight tokens (400/500/600/700).

### Not defects (evidence)

- **Contrast passes.** `#888` on `#050505` = 5.75:1 (AA), white on `#050505`
  = 20.38:1, `#00d4ff` on `#050505` = 11.51:1, black on `#00d4ff` = 11.86:1.
  Zero contrast findings in the token audit.
- **Spacing is on the 4 px grid.** All computed margins/paddings are multiples
  of 4 (24, 16, 48, 8). Zero spacing findings. The whitespace problem is
  distribution (item 7), not off-grid values.
- **The 40 px `h1` is legitimate** and is kept.
- **No horizontal overflow**: `scroll_width` 1440 = viewport 1440.
- **24 px star size** was reported as a type defect; the size itself is fine —
  the defect is using a star at all (item 5).

### Subjective preferences (not defects, recorded but not "fixed" as bugs)

- Dark canvas with cyan accent: brand direction, kept.
- Centered hero: conventional for the category; the refined page left-aligns it
  for a more product-like reading order, which is a design choice, not a repair.

## 3. Quality assessment (no numeric score)

No score is produced: there is no defined, reproducible weighting for these
observations, so any single number would be invented. Instead:

**Fails** — typography scale conformance (4 violations), heading hierarchy in
cards (18.72 px default), button hierarchy (two identical primaries), layout
frame consistency (three different left edges), iconography (rating star as
feature mark), vertical composition (211 px orphaned space), weight-token use
(800).

**Passes** — contrast (all pairs ≥ 4.5:1), spacing grid, no overflow, viewport
fill width, real capture integrity.

The defects above are the complete input to the single refined version in
`refined/saas_landing.html`. Everything else on the baseline page is left as it
is.
