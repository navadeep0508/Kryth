# Phase 2.9 — Baseline vs refined (single comparison, then stop)

Both pages were captured by the real KRYTH desktop app (Tauri + WebView2) on the
same machine, same app build, same procedure (`benchmarks/ui_quality/live_desktop_capture.py`),
at a 1440x900 CSS viewport with DPR 1.25.

| | Baseline | Refined |
| --- | --- | --- |
| Source | `baseline/saas_landing.html` | `refined/saas_landing.html` |
| Screenshot | `evidence/phase28/saas_landing_desktop.png` | `evidence/phase29/saas_landing_refined_desktop.png` |
| PNG size | 1800x1125, 52,829 bytes | 1800x1125, 83,467 bytes |
| sha256 | `dace63a9…37d9e1` | `62673eb1…847b2e` |
| Live viewport at capture | 1440x900, DPR 1.25 | 1440x900, DPR 1.25 |
| Document | 1440x900 | 1440x900 |
| Elements audited | 22 | 28 |
| Blank check | not blank (41,538 px, 63 bands) | not blank (41,538 px, 57 bands) |
| Run record | `evidence/phase28/…_evidence.json` | `evidence/phase29/saas_landing_refined_desktop_evidence.json` |
| Audit | `evidence/phase29/baseline_typography_audit.json` | `evidence/phase29/refined_typography_audit.json` |

Screenshot comparison: `evidence/phase29/comparison_baseline_vs_refined.png`
(side-by-side composite of the two real captures, both downscaled to 50%). I
inspected both PNGs at native size; the observations below come from those
images plus the live computed styles.

## Typography — before and after

| Bucket | Baseline | Refined |
| --- | --- | --- |
| Token matches | 14 | 27 |
| Intentional heading exceptions | 1 (h1 40 px) | 1 (h1 40 px) |
| Icon glyphs excluded | 3 (★ at 24 px) | 0 (no glyph is used as type) |
| **Genuine violations** | **4** | **0** |
| Weight deviations | 1 (logo 800) | 0 |
| Distinct live sizes | 7 (14.4, 16, 17.6, 18.72, 20, 24, 40) | 4 (14, 16, 20, 40) |

Per defect:

- `h3` card headings: 18.72 px browser default → **20 px, weight 600**, letter
  spacing -0.01em (token `--text-xl`, weight semibold). Body stays 16 px, so the
  card gap is now a real 20/16 step instead of 18.72/16.
- Lead paragraph `.sub`: 17.6 px → **20 px** (token). Kept large; nothing was
  shrunk.
- `h1`: 40 px before and after — unchanged, still a documented display size.
- Footer: 14.4 px → **14 px** (0.875rem token).
- Logo: 20 px / weight 800 → 20 px / **weight 700** (token).
- Card body copy: `#fff` at 16 px → **`#a1a1a6` at 16 px** (7.92:1 on `#050505`),
  so the heading colour is reserved for headings.

Hierarchy after: 40 (h1) / 20 (h3, lead) / 16 (body, buttons) / 14 (eyebrow,
card index, footer) — four sizes, all tokens or the documented display size.

## Spacing — before and after

Evaluator findings: **0 before, 0 after** (all computed margins/paddings are
multiples of 4 in both pages). The real spacing problems were layout, not grid:

| Observation | Baseline (measured) | Refined (measured) |
| --- | --- | --- |
| Frames on the page | hero 640 px centered at `x=400`, grid full-bleed at `x=24`, nav at `x=24` | single 1120 px container at `x=160`, content at `x=184` for nav, hero and cards |
| Left edges | 424 / 48.8 / 24 | 184 for all three sections; card content at 208.8 (24 px card padding) |
| Bottom of page | footer ends at 689 in a 900 px viewport → 211 px orphaned | footer ends at 900 exactly; `main` flexes |
| Card gaps | 24 px (on grid) | 24 px (on grid) |
| Vertical rhythm | hero→cards 48 px | hero→cards 64 px, cards→footer 94 px |

## Contrast — before and after

Zero contrast findings in both audits. Measured ratios (unchanged brand
palette; only text colours and the CTA text colour moved):

| Pair | Baseline | Refined | AA normal |
| --- | --- | --- | --- |
| Muted text on `#050505` | `#888` 5.75:1 | `#a1a1a6` 7.92:1 | pass |
| Headline on `#050505` | `#fff` 20.38:1 | `#f5f5f7` 18.72:1 | pass |
| Accent mark on `#050505` | `#00d4ff` 11.51:1 | `#00d4ff` 11.51:1 | pass |
| CTA label on `#00d4ff` | `#000` 11.86:1 | `#04141a` 10.59:1 | pass |
| Card copy on `#0b0b0e` | n/a (was `#fff` on `#050505`) | `#a1a1a6` 7.64:1 | pass |

No regression: the lowest ratio on either page is 5.75:1, well above 4.5:1.

## What else changed, and why it is evidence-backed

- **Button hierarchy.** Baseline: header and hero CTAs both `rgb(0,212,255)`,
  black text, 700, 48 px. Refined: header CTA is an outline button
  (transparent, 1 px `#232327` border, 44 px, weight 600); hero CTA is the only
  filled cyan button. One primary action per screen. Both keep `:focus-visible`
  rings (2 px accent, 2 px offset).
- **Iconography.** The three `★` (24 px accent) are replaced by a 20 px cyan
  diamond mark (`aria-hidden`) plus a mono index label (`01 / CI`). No glyph is
  rendered as type, so the audit's icon exclusion is no longer needed for this
  page — 0 excluded glyphs.
- **Distinctiveness.** Left-aligned hero with a mono eyebrow, hairline borders
  and a single soft radial glow replace the centered hero; the card body is
  de-emphasised. No gradient text, no emoji, no stock imagery, no purple-blue
  gradient mesh. Palette and typeface unchanged (Inter + mono accent).

## Remaining defects

1. **Cards 1–2 wrap to two body lines, card 3 to one.** Card heights are equal
   (grid stretch), but the internal rhythm differs by one line (24 px). Not
   fixed: shortening the copy would change the product text.
2. **Hero's right half is empty** below 1440 px (`section` 720 px wide in a
   1120 px container). Intentional for a left-aligned reading order, but it is
   asymmetric whitespace and a reviewer may read it as an imbalance.
3. **No responsive verification above/below 1440 or at 768.** The refined page
   has one breakpoint (`max-width: 768px`, 1 column, 32 px h1) and it was never
   rendered by a browser in this phase, so the mobile layout is unverified.
4. **Monospace stacks may fall back.** `JetBrains Mono` is not bundled; the
   eyebrow/index labels use the UI monospace fallback if the font is absent.
5. **Baseline issues outside this scope are untouched**: no nav links, no
   footer links, `© 2024` copy, and the demo page has no real destination for
   either CTA (`href="#"`).

## Regressions

None found in the measured set. Element count rose 22 → 28 (added eyebrow,
card index labels, logo sub-label, diamond marks), document width stayed 1440,
scroll width equals viewport width (no overflow), contrast did not drop below
AA, and every live font size is a token or the documented 40 px display size.
The one visible trade-off is the 20 px lead: it is a token, but it is larger
than the baseline's 17.6 px, so the hero occupies 391 px instead of 284.8 px —
that height is measured, not estimated.

## Reproduce

```bash
# real capture (app running with WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333)
python benchmarks/ui_quality/live_desktop_capture.py --debug-port 9333 \
  --html benchmarks/ui_quality/refined/saas_landing.html \
  --name saas_landing_refined_desktop \
  --out-dir benchmarks/ui_quality/evidence/phase29

# token-aware audit of either computed-style payload
python benchmarks/ui_quality/audit_page.py \
  --styles benchmarks/ui_quality/evidence/phase29/saas_landing_refined_desktop_computed_styles.json \
  --out benchmarks/ui_quality/evidence/phase29/refined_typography_audit.json
```

No numeric quality score is reported; the criteria above are the scoring
method, and they are reproducible from the two audits.
