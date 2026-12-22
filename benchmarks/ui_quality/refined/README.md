# Pass B — Refined (pipeline + visual_quality.py feedback loop)

**Status: BLOCKED — awaiting real execution.**

> **Phase 2.9 exception (single case, real capture):** `saas_landing.html` in
> this directory is one hand-refined page built from the validated Phase 2.8
> findings. It was captured by the real desktop app (WebView2, 1440x900, DPR
> 1.25) and audited. Evidence: `../evidence/phase29/`. This does not unblock the
> benchmark harness below, which still needs a provider and per-case runs.

This directory holds Pass B outputs for the three benchmark cases:

- saas_landing — Premium SaaS landing page
- devtool_dashboard — Developer tool dashboard
- dev_portfolio — Premium developer portfolio

## Expected artifacts (per case, per viewport)

```
refined/<case_id>/
  desktop.png   # 1440×900 real-browser screenshot
  tablet.png    # 768×1024 real-browser screenshot
  mobile.png    # 390×844 real-browser screenshot
  source.html   # generated source refined via visual_quality.py feedback
  dom_audit.json
  visual_findings.json  # from agent.harness.visual_quality
```

## Current state

No artifacts exist here. The benchmark could not execute because:

- The real browser / Tauri sidecar cannot launch headlessly in this
  environment (see `findings.md` and `results.json`).
- No screenshots were captured at any viewport.
- No DOM audit or `visual_quality.py` evaluation was performed against a real
  page.

**No fake screenshots or generated images are substituted.** Per the honesty
requirements, nothing here is labeled a real-browser capture.

## To unblock

Run:

```powershell
rtk python benchmarks/ui_quality/benchmark_harness.py refined
```

with a running Tauri desktop app / paired browser extension and a configured
LLM provider. This will populate this directory with real per-case screenshots,
DOM audit output, and visual findings.

## Relationship to Pass A

Compare `baseline/` vs `refined/` to measure whether the visual-quality
feedback loop reduces contrast/typography/spacing/overflow findings. That delta
determines whether to proceed to Visual Design Mode.
