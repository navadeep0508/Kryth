# KRYTH Phase 3 — Performance & Resource Reliability Report

## 1. Phase 2 Baseline vs. Phase 3 Verification

Phase 3 preserved all Phase 1 and Phase 2 startup optimizations (`bridge_bound_ms` `82.6 ms` median, `ws_connected` `4,924 ms` median, `react_mounted` `555 ms` median, `composer_interactive` `5,115 ms` median across 15 release launches; `first_submit -> agent_start` `799 ms`).

## 2. Resource Footprint (Packaged Release)

- **`kryth-desktop.exe`:** `28.7–29.0 MB` Working Set (`WS`) at `composer_interactive`.
- **`kryth-bridge-x86_64-pc-windows-msvc.exe`:** `138.6–145.5 MB` WS idle after connect; `~195–206 MB` WS during active multi-tool agent runs.
- **WebView2 (`msedgewebview2.exe`):** `12` processes for the main shell; internal browser & terminal stay deferred until opened.
- **`.acl_hardened` Marker Verification (`N_ACL`):** Verified marker creation on first harden and automatic re-hardening when the marker is deleted/missing.
- **Remaining Startup Limitation:** PyInstaller `--onefile` (`82.26 MB`) extraction takes `~2,954 ms` on each launch (`48%` of boot); moving to `--onedir` in NSIS is the recommended post-RC optimization for `< 3 s` warm starts.
