# KRYTH Desktop — M10.1 Clean-Machine & Interactive Acceptance Report

Date: 2026-11-28  
Branch: `feature/desktop`

---

## 1. Test Environment

- **Host OS**: Microsoft Windows 11 Home Single Language (`10.0.26200`, 64-bit)
- **RAM**: `15.41 GB`
- **Environment nature**: Developer workstation (has Python, Node.js, Rust, `uv`, and the KRYTH checkout; **not** a clean VM).
- **Clean Windows VM**: Unavailable in this terminal session (`BLOCKED`).
- **Interactive GUI automation / screenshots**: Unavailable in this terminal session (`UNVERIFIED`).

---

## 2. Artifact Verification (Phase 1)

| Artifact | Size | PE Arch | Authenticode | SHA-256 |
|---|---|---|---|---|
| `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` | `48,450,889` bytes (`46.21 MiB`) | `0x014c` (NSIS stub) | `NotSigned` | `13fa3204e19714e83f78738e50c4631976c87462767fd4f9c7dfcee8de058879` |
| `apps/desktop/src-tauri/target/release/kryth-desktop.exe` | `8,623,616` bytes (`8.22 MiB`) | `0x8664` (`x64`) | `NotSigned` | `d372552d6cb25b61203e3c9e620b8c1f8694f9720a38c9c0c613a979dd64b23a` |
| `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` | `46,568,596` bytes (`44.41 MiB`) | `0x8664` (`x64`) | `NotSigned` | `2dec360646066e556c528ac671c1ecc525dde863bb8fcf47a5f27d760d00ffc5` |

---

## 3. Clean-Machine, Installation, Interactive GUI & Uninstall Status

- **Clean Windows VM installation / first launch / real agent in installed app / uninstall / reinstall**: `BLOCKED` (no clean Windows VM available; developer workstation was not destructively overwritten). Use `docs/M10_MANUAL_GUI_ACCEPTANCE.md` on a clean Windows 10/11 VM.
- **Interactive WebView2 GUI clicking & screenshots**: `UNVERIFIED` (headless terminal session).

---

## 4. Installation Mode & Code Signing Review (Phase 9)

- **Installation mode (`apps/desktop/src-tauri/tauri.conf.json`)**: Currently `"installMode": "perMachine"`, which installs under `%ProgramFiles%` and requires Administrator UAC elevation. Switching to `"currentUser"` would allow standard-user installation without UAC and better match per-user `%LOCALAPPDATA%` discovery/session storage; left unchanged here to preserve the built M10 installer.
- **Code signing**: All three release artifacts are `NotSigned` (`Get-AuthenticodeSignature`). Production distribution requires a Windows Authenticode certificate + RFC 3161 timestamping to avoid Windows SmartScreen warnings.

---

## 5. Fresh Final Regression Results (Phase 10 & 12)

| Suite | Exact Command | Result | Scope |
|---|---|---|---|
| Full Python suite (incl. 54 browser tests) | `python -m pytest -q --tb=short` | `PASS` (`499 passed, 1 skipped` in `31.22s`) | Freshly executed in M10.1 |
| Browser Python suite | `python -m pytest tests/test_browser_manager.py tests/test_browser_orchestrator.py tests/test_browser_reliability.py -q --tb=short` | `PASS` (`54 passed` in `3.22s`) | Freshly executed in M10.1 |
| Rust fmt, tests, Clippy | `cargo fmt -- --check`, `cargo test --offline`, `cargo clippy --offline --all-targets -- -D warnings` | `PASS` (`18 passed, 0 failed`, `0 warnings`) | Freshly executed in M10.1 |
| Desktop frontend | `npm run type-check`, `npm test`, `npm run build` | `PASS` (`4 files, 10 tests`, built in `1.25s`) | Freshly executed in M10.1 |
| Standalone bridge `--describe` | `kryth-bridge-x86_64-pc-windows-msvc.exe --describe --cwd . --data-root $env:TEMP` | `PASS` (`kryth-bridge` `0.0.45`, protocol `1.0`) | Freshly executed in M10.1 |
| Standalone bridge live WS + model | `python m10_packaged_bridge_test.py` | `PASS` (no `PYTHONPATH`, HTTP 401 on bad token, `glob`/`read` on real model) | Inherited from M10 |
| TUI Bun tests | `bun test` (in `tui/`) | `BLOCKED` (`bun` is not installed on this machine) | — |

---

## 6. Release Decision

**`NOT READY FOR V1.0 RELEASE CANDIDATE`** — Automated Python (`499 passed`), Rust (`18 passed`), and frontend (`10 passed`) suites all pass, and the standalone sidecar + NSIS installer artifacts are verified (`SHA-256` recorded), but clean-machine VM installation/uninstall, interactive GUI acceptance, `bun test`, and Authenticode code signing remain incomplete.
