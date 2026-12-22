# Benchmark Case A — Premium SaaS Landing Page

**case_id:** `saas_landing`
**kind:** marketing / product landing page
**viewport targets:** desktop 1440×900, tablet 768×1024, mobile 390×844

## Prompt (sent to the KRYTH generation pipeline)

> Build a premium SaaS landing page for a fictional developer-tools product called "KRYTH Deploy".
>
> Requirements:
> - Distinctive visual identity (not a generic AI template): a cohesive color system, intentional typography, and a memorable hero.
> - Strong typography hierarchy: H1 hero, section headings, body, small caps/metadata.
> - Professional hero composition: headline, subheadline, primary CTA, and a live product preview (a browser window or dashboard mock) without relying on stock-photo clichés.
> - Thoughtful product presentation: a features section with 3–4 items, each with an icon, heading, and short description; avoid the "three identical cards" trope.
> - Excellent spacing and responsive layouts: a 4px spacing grid, consistent vertical rhythm, and layouts that reflow cleanly at 1440×900 (desktop), 768×1024 (tablet), and 390×844 (mobile).
> - Semantic HTML5 + CSS (single self-contained HTML file is acceptable). No JavaScript framework required.
>
> Success is judged by concrete visual findings (contrast, typography scale, spacing grid, alignment, responsive behavior), not an overall score.

## Success criteria (concrete checks)

- [ ] Hero H1 present; font size on the project type scale; contrast ≥ WCAG AA against background.
- [ ] Body text contrast ≥ WCAG AA; line height ≥ 1.5.
- [ ] Spacing values (margins/padding/gaps) are multiples of the 4px grid.
- [ ] No horizontal overflow at any viewport.
- [ ] Navigation collapses to a mobile menu at 390×844.
- [ ] No decorative gradients or excessive card borders (per `docs/UI_UX_SPEC.md`).
- [ ] Each feature item has icon + heading + description; cards not identical clones.

## Artifacts expected

- `baseline/saas_landing/{desktop,tablet,mobile}.png` — Pass A screenshots (real browser).
- `refined/saas_landing/{desktop,tablet,mobile}.png` — Pass B screenshots (real browser).
- Generated source code saved per case.
- DOM audit output + `visual_quality.py` findings per viewport.

## Status

`VERIFIED (Phase 3.0)` — the refined page was captured by the real desktop app
at 1440x900, 768x1024 and 390x844 with verified live CSS viewports. Evidence:
`evidence/phase30/saas_landing/`. One responsive defect was found and fixed
(light scrollbar on the dark page at 768/390). Remaining: `href="#"` CTAs,
text-dependent card wrapping, empty hero right half at 1440 (by design), mono
and sans fonts not installed on this machine.

Earlier (Phase 2) status was `BLOCKED` because no desktop frontend was running;
that blocker is resolved and the evidence above is real-browser output.

Phase 3.1: re-captured at 390, 430, 480, 640, 768, 1440 and landscape 844x390.
No horizontal overflow at any width; typography still 27 token matches, 0
violations. Contrast is now composited: 0 failures, 28 explicit
`contrast-unsupported` findings per viewport for text over the hero
`radial-gradient` (no ratio is invented for it). Navigation has no toggle, so
there is no drawer to test. Two CTAs still use `href="#"`; no destination was
invented. Evidence: `evidence/phase31/`.
