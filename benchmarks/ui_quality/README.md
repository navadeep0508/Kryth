# KRYTH Phase 2 — Visual Quality Benchmark Harness

Directory: `benchmarks/ui_quality/`

Purpose: establish whether KRYTH generates visually professional websites and
why it produces generic AI-looking interfaces. Three benchmark cases execute
through the real KRYTH pipeline with real browser screenshots at three
viewports, a DOM audit, and `agent.harness.visual_quality` evaluation — comparing
a baseline pass (existing pipeline) against a refined pass (pipeline + visual
quality feedback loop).

## What lives here

| Path | Contents |
|------|----------|
| `benchmark_cases/` | Case A (Premium SaaS landing page), Case B (Developer tool dashboard), Case C (Premium developer portfolio). Each holds the pipeline prompt, success criteria, expected artifacts, and status. |
| `baseline/` | Pass A outputs: screenshots, DOM audit, visual findings, README. |
| `refined/` | Pass B outputs: screenshots, DOM audit, visual findings, README. |
| `benchmark_harness.py` | Executable harness: run pipeline, capture screenshots at 1440×900 / 768×1024 / 390×844, DOM audit, `visual_quality.py` evaluation, write `results.json`. |
| `results.json` | Machine-readable execution record: per-case status, blocker reasons, bridge version, skills, tests executed. |
| `findings.md` | Root causes of visual problems, unverified areas, blockers, what is needed to unblock. |

## Honesty requirements (verbatim, binding)

These come from the Phase 2 directive and MUST be preserved:

1. **Never fabricate browser results.** Never label a generated image as a real-browser capture.
2. **Never claim mobile verification without rendering at mobile viewport dimensions** (390×844 here).
3. **Never count unit tests as visual-quality verification.** `tests/test_visual_quality.py` exercises pure functions; it is not a browser check.
4. **If the browser or sidecar cannot launch, document the blocker and stop the affected benchmark.** Do not proceed with fabricated data.
5. **Do not proceed to Visual Design Mode until this benchmark establishes what is actually missing.**

## How to run

```powershell
# From the repo root:
rtk python benchmarks/ui_quality/benchmark_harness.py both
```

Modes:
- `baseline` — Pass A only (existing pipeline).
- `refined` — Pass B only (pipeline + visual_quality.py feedback loop).
- `both` — baseline then refined, writing a combined `results.json`.

The harness writes `results.json` and per-pass artifacts under `baseline/` and `refined/`.

## Current status: BLOCKED

**Real browser unavailable.** The harness wires KRYTH's real dispatcher
(`KrythService._dispatch_browser_action`) into `InternalBrowserTool` and
attempts one navigate probe. The dispatcher emits `browser_action_request` and
waits 15s for a `browser_action_response` that never comes — no Tauri desktop
frontend (embedded WebView2) and no paired browser extension (via MCP `bsk_*`
tools) exists in this environment.

Exact error recorded in `results.json`:
> Internal webview action 'navigate' timed out after 15s.

Missing runtime dependency:
> Tauri desktop application with embedded WebView2 (Vulcan Code desktop
> frontend) running and connected to the Python bridge, OR the KRYTH Browser
> extension connected via MCP bsk_* tools.

Consequently:

- No screenshots were captured at any viewport (desktop 1440×900, tablet 768×1024, mobile 390×844).
- No DOM audit was performed.
- No `visual_quality.py` evaluation was run against a real page.
- No claim of real-browser verification is made for any case.

All three cases (saas_landing, devtool_dashboard, dev_portfolio) are recorded as
`status: "blocked"` in `results.json` with the exact blocker reason. The harness
executes the non-browser steps it can (bridge `--describe` → version `0.0.45`,
99 discovered skills) and honestly records the blocker rather than fabricating
screenshots or findings.

### Startup instructions (to unblock)

1. **Start the Tauri desktop app:**
   ```powershell
   rtk npm run tauri:dev
   ```
   Run from `apps/desktop/`. This launches the Vulcan Code desktop frontend with
   embedded WebView2, which connects to the Python bridge and responds to
   `browser_action_request` / `browser_action_response` IPC events.

2. **OR pair the KRYTH Browser extension** via MCP `bsk_*` tools (external
   dispatcher path).

3. **Configure an LLM provider** (`ANTHROPIC_API_KEY` or `GROQ_API_KEY`) so the
   agent generation pipeline can produce source per case.

4. **Re-run the harness:**
   ```powershell
   rtk python benchmarks/ui_quality/benchmark_harness.py both
   ```

### Manual verification procedure

1. Open the Tauri desktop app with the internal WebView2.
2. Generate a website HTML file for each benchmark case via the KRYTH pipeline.
3. Navigate to each generated HTML file in the WebView.
4. Capture real-browser screenshots at 1440×900, 768×1024, 390×844.
5. Run DOM audit: `agent.harness.verification.audit_dom_payload(payload)`.
6. Run visual quality checks: `agent.harness.visual_quality.evaluate_visual_quality(payload)`.
7. Compare baseline vs refined findings per case.
8. Only then decide whether to proceed to Visual Design Mode.

## Relationship to Phase 1

`agent/harness/visual_quality.py` (Phase 1) provides the concrete visual-quality
checks (WCAG contrast, typography scale adherence, 4px spacing grid, horizontal
overflow) as pure functions. `tests/test_visual_quality.py` (19 tests) passes
without a browser. The benchmark harness is the integration layer that runs those
checks against real captured pages — which requires the browser above.
