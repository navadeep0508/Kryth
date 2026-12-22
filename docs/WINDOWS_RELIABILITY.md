# Windows reliability requirements

## Runtime surfaces
Windows path canonicalization, user data roots, WebView2, Python discovery/packaging, ConPTY, PowerShell/CMD process trees, file locks, long paths, Unicode, shutdown and installer lifecycle all require Windows execution evidence.

## Current implementation
The Tauri app and Rust terminal/workspace modules exist. Rust sidecar discovery uses the configured data root and accepts Python camelCase metadata. Formatting passes; Rust tests are blocked by missing `webview2-com-sys v0.39.1`. No packaged desktop launch or clean install has been verified.

## Acceptance scenarios
Paths with spaces/Unicode; slow or failed startup; stale discovery; Python crash; broken bridge pipe; terminal Ctrl+C and long-running child; app exit with open stdin; descendant cleanup; file lock/external edit; high DPI; clean install, upgrade, uninstall and user-data preservation.

## Process rule
Every spawned process must be tracked and reaped on normal close, timeout, cancellation and error. Use a Windows Job Object or documented equivalent for terminal process trees. Never infer cleanup from parent exit alone.
