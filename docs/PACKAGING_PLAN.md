# Windows packaging plan

Status: not implemented as a releasable installer.

## Current facts
Tauri configuration and app icons exist. The desktop config points to `../dist`; package scripts invoke npm. A verified packaged Python bridge binary/resource and `externalBin` configuration are absent. No installer artifact or clean-machine test has been produced.

## Work required
1. Choose and document a reproducible Python sidecar packaging strategy and per-architecture target names.
2. Bundle Python/runtime dependencies and required native/browser assets without requiring a development Python install.
3. Configure Tauri NSIS/WiX targets, product metadata, icons, upgrade identity and per-user data behavior.
4. Build from pinned npm/Cargo/Python dependency inputs in clean Windows CI.
5. Test install, upgrade, launch, bridge start/stop, CLI/PyPI independence, data preservation and uninstall in disposable profiles.
6. Document signing and updater decisions; never imply a signature until verified.

## Release gate
The installer is blocked until frontend and Rust builds pass, the packaged sidecar starts, and clean install/upgrade/uninstall evidence is recorded.
