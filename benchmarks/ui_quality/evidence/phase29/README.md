# Phase 2.9 evidence — genuine visual quality evaluation

Scope: validate the eight Phase 2.8 typography findings against the real KRYTH
tokens, review the real screenshot, freeze the baseline, build one refined page,
capture it with the same real WebView2 path, and compare. Then stop.

| File | What it is |
| --- | --- |
| `baseline_typography_audit.json` | Token-aware audit of the immutable Phase 2.8 computed styles (22 elements) |
| `baseline_review.md` | Screenshot review + validated findings (tasks 2 and 3) |
| `saas_landing_refined_desktop.png` | Real WebView2 capture of `refined/saas_landing.html`, 1800x1125 px, DPR 1.25 |
| `saas_landing_refined_desktop_computed_styles.json` | Live computed styles of the refined page (28 elements) |
| `saas_landing_refined_desktop_evidence.json` | Capture run record (viewport, PNG validation, findings) |
| `refined_typography_audit.json` | Token-aware audit of the refined page |
| `comparison.md` | Baseline vs refined report (task 5) |
| `comparison_baseline_vs_refined.png` | Side-by-side composite of the two real captures |

Baseline evidence is in `../phase28/` and is unmodified; this directory never
writes there.

## Outcome in one line

Eight reported typography findings resolved into **14 token matches, 1
intentional heading exception (h1 40 px, kept), 3 icon glyphs that are not type,
and 4 genuine defects**; the refined page re-captures at **27 token matches, 1
heading exception, 0 violations, 0 weight deviations, 0 spacing or contrast
findings**.

## Reproduce

Requires the desktop app running with
`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333`.

```bash
python benchmarks/ui_quality/live_desktop_capture.py --debug-port 9333 \
  --html benchmarks/ui_quality/refined/saas_landing.html \
  --name saas_landing_refined_desktop \
  --out-dir benchmarks/ui_quality/evidence/phase29

python benchmarks/ui_quality/audit_page.py \
  --styles benchmarks/ui_quality/evidence/phase29/saas_landing_refined_desktop_computed_styles.json \
  --out benchmarks/ui_quality/evidence/phase29/refined_typography_audit.json
```

Re-running the capture overwrites the refined PNG and JSON in this directory;
that is intentional, since only Phase 2.8 evidence is immutable.

## Limits

- No numeric quality score: no weighted, reproducible method was defined.
- One viewport (1440x900). The refined page's 768 px breakpoint was not rendered.
- No simulated input: every number comes from the live page in WebView2 or from
  the PNG bytes.
