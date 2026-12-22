# Phase 3.2 — final verification and readiness

This phase verifies the Phase 3.1 pipeline against the real provider, real
keyboard input and the full test suite. It fixes nothing except the one genuine
contrast failure. Every claim below comes from a file in this directory or a
command that ran here.

## 1. Real provider generation

Provider, model and endpoint were **not** changed: NVIDIA NIM
(`https://integrate.api.nvidia.com/v1`), `nvidia/nemotron-3.5-super-vl-120b-a12b`,
from the user's `~/.kryth/config.json`. No credential is printed or stored in
this evidence.

### 1a. Complete page (real run)

```
rtk python benchmarks/ui_quality/generate_case.py --case dev_portfolio --attempts 2
```

| Field | Measured |
| --- | --- |
| Generation ID | `20261210T211607-2e91e742` |
| Attempts used | 1 of 2 |
| Duration | 180.5 s |
| `finish_reason` | `stop` |
| Usage | prompt 199, completion 13593, reasoning 8094 |
| HTML size | 18412 characters, 1666 visible characters |
| Recorded `html_sha256` | `0836279c3cc39258a9ab5f8869cce434b55966c71b62f0859ca55a0b858c4145` |
| `sha256sum` of the saved file | `0836279c…c4145` — identical |
| Guard status | `ok` |
| `generated_html_written` | `true` |
| Exit code | 0 |

Artifacts: `cases/dev_portfolio/generation/20261210T211607-2e91e742/`
(`raw_response.txt` 19156 bytes, `generated.html` 18415 bytes, `attempt.json`),
plus `cases/dev_portfolio/generation.json` and `cases/dev_portfolio/generated.html`.

The raw answer is 12 characters longer than the saved HTML (18424 vs 18412):
`extract_html` removes the opening and closing fences.

### 1b. Output-budget exhaustion and empty output (real run)

The case prompt needs more than 13k tokens, so it cannot be pushed into a
budget failure without a smaller budget. The provider was therefore asked, with
the same client and model, to answer a short page prompt at a small
`max_output_tokens`. The response was not edited or mocked; the provider chose
where to stop.

Evidence: `generation/real_budget_probe.json`.

| Requested budget | `finish_reason` | Usage | Text returned | Guard status |
| --- | --- | --- | --- | --- |
| 16 | `length` | 16 completion = 16 reasoning, 0 content | 0 characters | `empty` (with `finish_reason: length` recorded) |
| 3000 | `stop` | 830 completion = 449 reasoning | 1373 characters | `ok` |

So the provider does stop with `finish_reason: "length"` when the budget runs
out, and the guard rejects that answer: no `generated.html` is written and the
run exits 1. Note one nuance: an answer that is empty **because** the budget was
used up is reported as `empty`; the budget cause is visible in
`finish_reason`, not in `status`. The rejection is correct either way.

### 1c. What could not be reproduced

- **Truncated output.** The provider returned either a complete document
  (`stop`) or nothing (`length`). A half-written document with `finish_reason:
  stop` did not occur in these runs, and forcing one would mean editing the
  provider answer, which this phase forbids.
- **Non-budget empty output.** The model always produced content when the
  budget allowed it.

Those paths stay covered by deterministic tests with injected output:
`tests/test_generation_guard.py` (13 tests — empty, whitespace, budget
exhaustion, truncation, unclosed markup, fragment only, missing content,
missing required markup, retry-then-success, retry exhaustion).
`tests/test_generation_guard.py tests/test_contrast_compositing.py` → **34 passed**.

## 2. Genuine keyboard input

The app shell and the page under test are separate WebView2 controls in one
Tauri window, so CDP (attached to the shell) and the app's `press_key` action
cannot reach the page. The smallest native mechanism that works is Win32
`SendInput` to the page's own `Chrome_RenderWidgetHostHWND`, which the new
`benchmarks/ui_quality/keyboard_probe.py` finds by diffing the render windows
before and after `browser_open`.

Measured detail:

- `SetForegroundWindow` + `SetFocus` from the probe process does **not** move
  keyboard focus into the child WebView2 (`GetFocus` never matched and no key
  arrived). One real left click on the page's top-left padding gives Chromium
  the focus; the probe then sends real virtual-key events. This is the smallest
  working input mechanism, and it switches the app window to the foreground for
  the duration of the run.
- The page records every `keydown` with `event.isTrusted`. All recorded keys are
  trusted, so the evidence cannot come from a synthetic `KeyboardEvent`:
  devtool_dashboard 25, dev_portfolio 19, saas_landing 12.

```
rtk python benchmarks/ui_quality/keyboard_probe.py --case devtool_dashboard \
  --html benchmarks/ui_quality/cases/devtool_dashboard/refined.html \
  --width 389 --height 844
```

### Sequential Tab order (real keys, 389×844, live viewport 390×844)

devtool_dashboard, 8 Tab presses:

| # | Element | `:focus-visible` | Computed outline |
| --- | --- | --- | --- |
| 1 | button `navToggle` | true | `solid 1.6px rgb(99,102,241)` |
| 2 | button "Notifications" | true | `solid 1.6px rgb(99,102,241)` |
| 3 | button "User profile" | true | `solid 1.6px rgb(99,102,241)` |
| 4 | a "Dashboard" (breadcrumb) | true | `auto 0.8px rgb(16,16,16)` |
| 5 | a "Services" (breadcrumb) | true | `auto 0.8px rgb(16,16,16)` |
| 6 | button "Run Pipeline" | true | `solid 1.6px rgb(99,102,241)` |
| 7 | div "CPU 42% Memory 68% Disk I/O 23%" | true | `auto 0.8px rgb(16,16,16)` |
| 8 | a "View all alerts" | true | `solid 1.6px rgb(99,102,241)` |

dev_portfolio: "View selected work" → "hello@elaravoss.dev" → "GitHub" →
"LinkedIn" → "Twitter" → body (focus leaves the page into the browser chrome) →
"ELARAVOSS" logo → button "Open menu". All `:focus-visible: true`,
`auto 0.8px` outlines.

saas_landing: "Get Started" → "Start Deploying" → body → wraps. Both buttons
show `solid 1.6px rgb(0,212,255)`. The page has only two focusable elements; the
navigation links are not focusable, and there is no drawer.

**Shift+Tab** moves backwards in the same order on all three pages (for example
`View all alerts → CPU panel → Run Pipeline` on the dashboard), with
`:focus-visible: true` throughout.

### Enter, Space, Escape and focus return (drawer pages)

| Step | devtool_dashboard | dev_portfolio |
| --- | --- | --- |
| Tabs to reach the toggle | 13 more real Tab presses | 2 more real Tab presses |
| Enter | `aria-expanded` false → **true**, panel on screen at x=0, width 260 | false → **true**, panel at x=112, width 262 |
| Escape while open | **stays open** (`aria-expanded` still `true`) | **stays open** |
| Enter again | closes; `aria-expanded: false`, panel off screen at x=-260 | closes; `aria-expanded: false` |
| Focus after closing | still on the toggle | still on the toggle |
| Space on the toggle | reopens the drawer | reopens the drawer |

Screenshots (real PNGs from the page):
`devtool_dashboard/refined/<run>/devtool_dashboard_kbd_drawer_open_enter.png`,
`…_after_escape.png` (drawer still open), `…_after_space.png`,
`…_focus_after_tabs.png` (indigo ring on "View all alerts"),
`…_step3.png`; the same set for dev_portfolio, and step shots for saas_landing.

**Defect found:** neither drawer page handles Escape, and neither returns focus
after a click on the overlay. Keyboard users can open the drawer with Enter or
Space and close it only with Enter on the toggle.

## 3. The contrast failure

`#ef4444` on the composited `#2d1925` measured 4.37:1. Verified before changing
anything:

- The failing element is `span.status.status--crit` ("Down", "Critical"), with
  `font-size: 0.6875rem` (**11 px**) and `font-weight: 700`. WCAG AA large text
  starts at 18.66 px bold or 24 px normal, so the **4.5:1 normal-text**
  threshold applies. The finding was correct.
- The background is real: `rgba(239,68,68,0.15)` over the page surface
  `#0b1120` composites to `#2d1925`. Recomputing the ratio by hand gives
  4.369:1, matching the evaluator.

Correction (design only, evaluator untouched): `.status--crit` text now uses
`#f87171` (red-400, 5.94:1) while the fill and border stay unchanged. Only the
`refined.html` artifact changed; the model's `generated.html` is left as the
model wrote it.

Verified with a new full capture at 7 viewports:

```
rtk python benchmarks/ui_quality/capture_case.py --case devtool_dashboard --pass refined \
  --html benchmarks/ui_quality/cases/devtool_dashboard/refined.html \
  --viewports desktop,tablet,mobile,w430,w480,w640,landscape \
  --out-dir benchmarks/ui_quality/evidence/phase32/capture/devtool_dashboard/refined/20261210T2110-contrastfix
```

Result: desktop 0 findings; every other viewport 1 `spacing-off-grid` warning
(`margin -1px` on the visually-hidden `span.sr-only`, pre-existing). **Zero
contrast findings at any viewport.** Manifest: `complete: true`,
`html_unchanged: true`, HTML SHA-256 `9f13a142…f7b834` before and after.

## 4. Full-suite stability

`tests/test_phase4_streaming_bridge.py::test_service_sync_progress_from_worker_thread`

- **Six consecutive full-suite runs**: 1090 passed, 4 skipped each
  (121–133 s). The earlier failure did not return.
- **500 direct iterations** of the same scenario in one process (worker thread
  → `call_soon_threadsafe` → `_flush_progress` → drain task): 0 lost events.
- Reading the code: the worker schedules `put_nowait` on the loop before
  `asyncio.to_thread` returns, and the loop runs callbacks in order, so
  `_flush_progress` sees the queued item. That is why it does not reproduce.
- The test does depend on that ordering: `_flush_progress` calls
  `queue.join()`, and `join()` returns immediately when the queue is empty. If
  the thread's callback ever ran after the coroutine resumed, the drain task
  would take the `None` stop marker first and the event would be lost. The test
  has no timeout, no retry and no assertion that the queue was non-empty before
  the join, so such a run would fail rather than wait.
- Found while investigating: `detect_available_shells()` is
  `lru_cache(maxsize=1)` and its WSL probe uses a 2-second timeout, so the
  detected shell list changes between runs on this machine (3 shells one run, 4
  the next). The failing test uses `shells[0]`, which is always `cmd.exe` here,
  so that did not cause the failure, but it makes shell-dependent tests
  order-sensitive by construction.

Classification: intermittent, timing-dependent, not reproducible on demand. It
is not "unrelated": it is a real race in the test's assumption that the thread's
callback has run before `_flush_progress` returns, in the same code path the
service uses for cross-thread progress.

## 5. Outstanding defects and limitations

Verified defects (not fixed in this phase; fixing pages was out of scope except
the contrast item):

1. **No Escape handling on either drawer.** devtool_dashboard and dev_portfolio
   keep the drawer open on Escape, and clicking the overlay leaves focus on the
   overlay, not back on the toggle.
2. **Mixed focus indicators.** Custom rings exist only for `.nav-link`, `.btn*`
   and `.input` (dashboard) and `.btn` (saas). Breadcrumb links on the dashboard
   and all links on dev_portfolio rely on the browser default
   (`outline: auto 0.8px`, computed colour near-black). Whether that ring is
   visible on the dark dashboard cannot be told from the computed value, which
   does not report the painted colour of an `auto` outline.
3. **17 placeholder links** (`href="#"`), 1 `margin -1px` off-grid.
4. **dev_portfolio type scale**: 51–54 sizes off the KRYTH UI scale (by design).

Limitations of this phase:

1. Keyboard runs use one page size (389×844 → live 390×844). Wider layouts were
   not keyboard-tested.
2. One stray `Alt` keydown appears right after a programmatic window
   activation. It comes from the browser restoring modifier state, not from the
   probe's key list, so the Tab count and focus order are unaffected, but the
   log contains it.
3. The probe brings the app window to the foreground and clicks once inside the
   page to give Chromium focus. It restores the mouse position but not the
   previously focused window.
4. External links are still unverified, gradients stay `contrast-unsupported`
   by design, and nothing above 1440 px was tested.
5. No `generated.html` from the new real generation was captured or audited:
   the fixed real run produced a fresh dev_portfolio page, and capture was run
   only for the corrected dashboard page.

## Reproduce

```bash
# Real generation (provider/model from ~/.kryth/config.json)
rtk python benchmarks/ui_quality/generate_case.py --case dev_portfolio --attempts 2

# Real small-budget behaviour (writes generation/real_budget_probe.json)
rtk python benchmarks/ui_quality/evidence/phase32/generation/real_budget_probe.py

# Genuine keyboard input (app running with --remote-debugging-port=9333)
rtk python benchmarks/ui_quality/keyboard_probe.py --case devtool_dashboard \
  --html benchmarks/ui_quality/cases/devtool_dashboard/refined.html \
  --width 389 --height 844 --screenshot-at 3

# Capture after the contrast fix
rtk python benchmarks/ui_quality/capture_case.py --case devtool_dashboard --pass refined \
  --html benchmarks/ui_quality/cases/devtool_dashboard/refined.html \
  --viewports desktop,tablet,mobile,w430,w480,w640,landscape

# Full suite
rtk python -m pytest -q --tb=long
```
