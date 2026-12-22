# ADR 0004: WebView2 single-active overlay strategy

Status: accepted.

## Context
KRYTH Browser renders live pages in native WebView2 webviews. When multiple tabs or the editor were visible, inactive webviews overflowed the preview container and rendered side-by-side.

## Decision
- The frontend owns positioning/clipping. Agent-driven `open_or_navigate`/`switch_tab` pass zero bounds so the frontend controls `browser_set_bounds`.
- Rust `switch_tab` and `set_bounds` hide every inactive tab's webview and show/position only the active tab, clamped to the main window.
- Bounds are re-synced periodically (400 ms) while the agent is busy and on tab switch/create/editor switch.

## Consequences
WebView2 surfaces never overflow the preview container; only one tab is visible at a time. Native bounds remain authoritative for visibility but the frontend remains the source of truth for geometry.