# KRYTH Release Roadmap

## Goal
Ship a single cohesive release that combines the managed Patchright browser migration with a cleaner, calmer desktop UI.

## Current state
- Managed browser works end to end on the desktop dev app.
- Patchright engine tests pass.
- Desktop frontend tests pass.
- TypeScript type-check passes.
- Production frontend build passes.
- Rust build passes.
- Rust unit tests remain environment-blocked on this machine by `STATUS_ENTRYPOINT_NOT_FOUND`.

## Release scope
### Must ship
- Managed browser as the default browser surface.
- Clean browser chrome: one tab bar, one toolbar, minimal contextual strip.
- Composer gray card with plan + summary + `ask_user` inside the tray.
- Settings as a single tabbed view without the secondary sidebar.
- Skills & Plugins as a clean directory with search, add menu, and tabs.

### Nice to have before release
- Light/dark theme polish across panels.
- Upload/download UI proof in the running app.
- Final visual QA screenshots.

## Verification
- `npm run type-check`
- `npm test`
- `npm run build`
- `cargo build`
- `PYTHONPATH=. .venv/Scripts/pytest.exe tests/test_patchright_engine.py -q`
- Manual live verification of browser + composer + settings + skills.

## Known risks
- Rust unit tests are not usable here yet.
- Packaging a standalone bridge with Patchright inside PyInstaller is non-trivial; the dev sidecar path is the primary verification path for now.
