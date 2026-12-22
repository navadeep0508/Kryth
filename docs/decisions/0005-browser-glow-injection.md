# ADR 0005: Browser input-lock glow injection

Status: accepted.

## Context
While the agent drives the browser, the page must be visually marked and input-locked without disrupting the live WebView2 surface.

## Decision
- Rust injects `LOCK_ON_JS`/`LOCK_OFF_JS` which create an idempotent full-viewport overlay (`pointer-events: none`) with a soft cyan inset box-shadow at z-index 2147483647.
- Injection happens on both `Started` and `Finished` page-load events so reloads preserve the overlay.
- The frontend holds the glow ON across consecutive browser tool calls using a ~2000 ms grace timer that resets on a new browser tool start; it cancels immediately on "Take Control", "Stop", or turn end.
- `browser_set_input_lock` only injects into webviews whose recorded URL uses an http(s) scheme, validating the tab id.

## Consequences
Glow is continuous across multi-step browser tasks and turns off promptly on user control or turn completion. Overlay injection cannot target arbitrary frames.