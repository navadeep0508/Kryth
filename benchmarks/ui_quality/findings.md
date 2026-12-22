# KRYTH Phase 2 — Visual Quality Findings

Status: **BLOCKED** — benchmark could not execute end-to-end because the real
browser / Tauri sidecar cannot launch headlessly in this environment.

This document records: (a) root causes of the visual problems KRYTH is
suspected to produce, (b) what is unverified, (c) the blocker, and (d) what is
needed to unblock. No claim is made that any finding was observed on a real
rendered page.

## 1. Root causes of suspected visual problems (hypotheses, not observations)

These are hypotheses drawn from the Phase 1 design research
(`memory/design-research-findings.md`) and the existing design system. They must
be confirmed or refuted by the benchmark once unblocked.

### a. Generic AI-looking interfaces

**Suspected cause:** The generation pipeline relies on existing design skills
(taste, shadcn-ui, ui-ux-pro-max, frontend-design, etc.) without a dedicated
Visual Critic / Visual Refinement loop that enforces concrete visual-quality
constraints. Outputs converge toward "safe" template compositions (centered
hero, three identical cards, decorative gradients, excessive card borders)
because no automated check penalizes them.

**Concrete checks to run (via `visual_quality.py`):**
- Typography scale adherence — are font sizes on the project type scale?
- WCAG contrast — is body text ≥ AA against its background?
- 4px spacing grid — are margins/padding/gaps multiples of 4px?
- Horizontal overflow — any viewport where `scroll_width > inner_width`?

### b. Missing visual feedback loop (Pass A vs Pass B)

**Suspected cause:** Pass A (existing pipeline) generates once and stops. There
is no refinement pass that re-runs `visual_quality.py` findings back into the
generator to fix contrast, scale, spacing, or overflow issues. The benchmark
intends to compare Pass A vs Pass B to isolate how much of the "generic AI look"
is removable via automated visual feedback.

### c. No concrete visual quality evaluation (prior to Phase 1)

**Status:** Addressed by Phase 1 — `agent/harness/visual_quality.py` now provides
concrete checks (contrast, typography, spacing, overflow) returning
`VisualFinding` instances rather than one subjective score. Unit-tested
(19 tests, green). The benchmark harness integrates these checks against real
captured pages once the browser is available.

## 2. What is unverified

Every item below requires a real browser rendering generated KRYTH output:

| Area | Required evidence | Status |
|------|-------------------|--------|
| Real-browser screenshots | 1440×900 / 768×1024 / 390×844 per case per pass | UNVERIFIED (browser unavailable) |
| DOM audit findings | horizontal overflow, `<main>` padding, console/runtime errors | UNVERIFIED |
| Visual quality findings | contrast/typography/spacing/overflow per captured page | UNVERIFIED |
| Mobile verification | rendering at 390×844 specifically | UNVERIFIED (never claim without it) |
| Baseline vs refined delta | visual findings reduced in Pass B vs Pass A | UNVERIFIED |
| Screenshot authenticity | real browser capture, not generated image | N/A (blocked) |

Unit tests in `tests/test_visual_quality.py` verify the *checking functions*,
not any rendered page. They do **not** count as visual-quality verification of
KRYTH output.

## 3. Blocker

**Real browser / Tauri sidecar cannot launch headlessly in this environment.**

### Phase 2.5 diagnosis (exact, verified)

The benchmark harness now wires KRYTH's real browser dispatcher —
`KrythService._dispatch_browser_action` (registered in
`kryth/bridge/service.py:_open_agent`, line ~349) — into
`tools/browser/webview_tool.InternalBrowserTool` via
`InternalBrowserTool.set_dispatcher(service._dispatch_browser_action)`.

**Wiring succeeds.** The dispatcher is correctly connected. The failure occurs
at execution time:

1. The harness calls `execute_action("navigate", {"url": ...})`, which invokes
   `service._dispatch_browser_action("navigate", {...})`.
2. The dispatcher emits a `browser_action_request` BridgeEvent and then awaits
   `asyncio.wait_for(future, timeout=15.0)` for a `browser_action_response`.
3. No Tauri desktop frontend (embedded WebView2) and no paired browser extension
   (via MCP `bsk_*` tools) exists in this environment to consume the request and
   emit the response.
4. The 15s internal timeout fires with:
   > **Internal webview action 'navigate' timed out after 15s.**

The result carries `browser_unavailable: True` and `error_retryable: False`.

### Missing runtime dependency (exact)

One of the following must be running and connected to the Python bridge:

- **Tauri desktop application** with embedded WebView2 (Vulcan Code desktop
  frontend), started via `rtk npm run tauri:dev` from `apps/desktop/`, which
  responds to `browser_action_request` / `browser_action_response` IPC events.
- **KRYTH Browser extension** paired and connected via MCP `bsk_page` /
  `bsk_inspect` / `bsk_interact` tools (external dispatcher path).

Neither is available headlessly here.

### Additional constraints

- No `ANTHROPIC_API_KEY` is configured (only `GROQ_API_KEY` + a local gateway
  at `http://127.0.0.1:8082`), so the agent generation pipeline cannot run end
  to end anyway.
- `tools/browser/webview_tool.InternalBrowserTool` requires a dispatcher set by
  an agent session connected to a running Tauri app / paired extension. None
  exists here.

### Effect

All three cases (saas_landing, devtool_dashboard, dev_portfolio) are
`status: "blocked"` in `results.json`. No screenshots, DOM audit, or
`visual_quality.py` evaluation was performed against a real page. No fabricated
data is substituted. `browser_available: false`.

## 4. Startup instructions (to unblock)

1. **Start the Tauri desktop app:**
   ```powershell
   rtk npm run tauri:dev
   ```
   Run from `apps/desktop/`. This launches the Vulcan Code desktop frontend with
   embedded WebView2, which connects to the Python bridge and responds to
   `browser_action_request` / `browser_action_response` IPC events.

2. **OR pair the KRYTH Browser extension** via MCP `bsk_*` tools if using the
   external dispatcher path (`browser_target = "external"` or `"auto"`).

3. **Configure an LLM provider** (`ANTHROPIC_API_KEY` or `GROQ_API_KEY`) so the
   agent generation pipeline can produce source per case.

4. **Re-run the harness:**
   ```powershell
   rtk python benchmarks/ui_quality/benchmark_harness.py both
   ```

## 5. Manual verification procedure

Once the Tauri app or browser extension is running:

1. Open the Tauri desktop app with the internal WebView2.
2. Generate a website HTML file for each benchmark case via the KRYTH pipeline.
3. Navigate to each generated HTML file in the WebView.
4. Capture real-browser screenshots at 1440×900 (desktop), 768×1024 (tablet),
   390×844 (mobile).
5. Run DOM audit:
   `agent.harness.verification.audit_dom_payload(payload)`
6. Run visual quality checks:
   `agent.harness.visual_quality.evaluate_visual_quality(payload)`
7. Compare baseline vs refined findings per case.
8. Only then decide whether to proceed to Visual Design Mode.

## 6. What is needed to unblock

1. **Running Tauri desktop app or paired browser extension** exposing the
   `InternalBrowserTool` dispatcher, so the harness can navigate to generated
   HTML and capture real screenshots at 1440×900, 768×1024, and 390×844.
2. **Configured LLM provider + session + approval callbacks** so the agent
   generation pipeline produces source per case.
3. **Execute both passes** and capture per-case screenshots, DOM audit, and
   `visual_quality.py` findings.
4. **Compare baseline vs refined** to establish what visual problems the
   feedback loop actually fixes — this is what determines whether to proceed to
   Visual Design Mode.

## 5. Deliverables status

| File | Status |
|------|--------|
| `benchmark_cases/saas_landing.md` | Written (status BLOCKED) |
| `benchmark_cases/devtool_dashboard.md` | Written (status BLOCKED) |
| `benchmark_cases/dev_portfolio.md` | Written (status BLOCKED) |
| `benchmark_harness.py` | Written; executes honestly, records blocker |
| `README.md` | Written (this file's sibling) |
| `results.json` | Generated; all cases blocked, browser_available=false |
| `findings.md` | This document |
| `baseline/README.md` | Written; awaiting real execution |
| `refined/README.md` | Written; awaiting real execution |
| Visual Design Mode | **Not started** — blocked until benchmark establishes what's missing |
