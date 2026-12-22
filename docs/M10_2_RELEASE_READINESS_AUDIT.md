# KRYTH Desktop — M10.2 Release Readiness Audit

Date: 2026-11-28  
Branch: `feature/desktop`

---

## 1. Repository & Configuration Audit

- **Branch**: `feature/desktop` (uncommitted M6–M10.1 desktop, docs, and TUI changes preserved).
- **Tauri config** (`apps/desktop/src-tauri/tauri.conf.json`):
  - `productName`: `KRYTH`, `version`: `0.1.0`, `identifier`: `com.kryth.desktop`
  - `bundle.externalBin`: `["binaries/kryth-bridge"]`
  - `bundle.targets`: `["nsis"]`
  - `bundle.windows.nsis.installMode`: evaluated in `docs/M10_2_WINDOWS_INSTALLATION_MODE.md`.
- **Rust sidecar resolution** (`apps/desktop/src-tauri/src/sidecar/mod.rs`):
  - `#[cfg(debug_assertions)]`: prefers `kryth-bridge`, falls back to `python -m kryth.bridge`.
  - `#[cfg(not(debug_assertions))]`: requires bundled `kryth-bridge`, surfaces explicit error without falling back to system Python.
- **Release workflow** (`.github/workflows/desktop-windows-release.yml`): Present; hardened in M10.2 with SHA-256 artifact checksums, TUI Bun gate, and optional protected-secret Authenticode signing.

---

## 2. Pre-M10.2 Artifact Inventory (from M10.1)

| Artifact | Size | PE Arch | Authenticode | SHA-256 |
|---|---|---|---|---|
| `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` | `46,568,596` bytes (`44.41 MiB`) | `0x8664` (`x64`) | `NotSigned` | `2dec360646066e556c528ac671c1ecc525dde863bb8fcf47a5f27d760d00ffc5` |
| `apps/desktop/src-tauri/target/release/kryth-desktop.exe` | `8,623,616` bytes (`8.22 MiB`) | `0x8664` (`x64`) | `NotSigned` | `d372552d6cb25b61203e3c9e620b8c1f8694f9720a38c9c0c613a979dd64b23a` |
| `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` | `48,450,889` bytes (`46.21 MiB`) | `0x014c` (NSIS stub) | `NotSigned` | `13fa3204e19714e83f78738e50c4631976c87462767fd4f9c7dfcee8de058879` |
