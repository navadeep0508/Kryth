# Test strategy

## Gates
- Python runtime/CLI: `rtk python -m pytest -q --tb=short`; historical baseline 496 passed/1 skipped, latest observed 497 passed/1 skipped.
- TUI: from `tui`, `rtk bun test` and `rtk npx tsc --noEmit` when applicable.
- Desktop frontend: from `apps/desktop`, `rtk npm run type-check`, `rtk npm test`, `rtk npm run build`.
- Rust: from `apps/desktop/src-tauri`, `rtk cargo fmt -- --check`, `rtk cargo test`, `rtk cargo clippy --all-targets`.
- Integration: real sidecar, authenticated session, streaming, approval, cancellation, reconnect, terminal lifecycle and restart.
- Windows release: build/install/upgrade/uninstall and CLI independence on a clean/disposable profile.

## Evidence rules
Mocks are for isolated units; they cannot prove production integration. Record command, result/count, duration if useful, environment and blocker. A test not executed is unverified; unavailable dependencies mean blocked. Keep baseline reports immutable and append new dated evidence to the live tracker.

## Safety
Use disposable workspaces for destructive tests. Never delete user files or use production credentials. Ensure spawned processes are reaped even when the assertion fails.
