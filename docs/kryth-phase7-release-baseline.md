# KRYTH Phase 7 — Release Baseline Audit

**Audit Date:** 2026-12-24  
**Release Version:** `0.1.0`  
**Certified Build Source:** Phase 6 RC (`artifacts/phase-6/rc/`)

---

## 1. Repository & Tag State

- **Current Branch:** `main`
- **Current `HEAD` Commit:** `66cb2a8fe09b895ff6e7b99d083445cd45e80988`
- **Working Tree Status:** Dirty — contains Phase 6 source fixes (`agent/harness/*`, `apps/desktop/src/kryth/KrythExecutionView.tsx`, `apps/desktop/src/services/rightPanelSelection.ts{,.test.ts}`, `apps/desktop/src-tauri/src/lib.rs`, `kryth/bridge/service.py`, `prompts/*`, `tools/registry.py`, `tests/*`, `docs/*`, and `m KRYTH-BROWSER`).
- **Local `v0.1.0` Tag:** Points to `66cb2a8fe09b895ff6e7b99d083445cd45e80988`
- **Remote `origin/refs/tags/v0.1.0`:** Points to `470aecd3855bdb413d95e4ea87d4139a2c490d22` (**mismatch** with local `HEAD` and Phase 6 RC; updating the remote tag requires explicit maintainer authorization).
- **GitHub CLI (`gh`):** Not installed on host (`gh CLI not installed`); GitHub Release visibility cannot be queried or mutated automatically from this environment.

---

## 2. Certified Phase 6 RC Distributables (`artifacts/phase-6/rc/`)

| Artifact | Filename | Size (bytes) | SHA-256 |
|---|---|---:|---|
| Windows Installer (NSIS) | `KRYTH_0.1.0_x64-setup.exe` | `96,277,977` | `1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99` |
| Desktop Executable | `kryth-desktop.exe` | `18,508,288` | `25d7de08deab83bcd1d3a2f979e9c387c6a334ccbec4f528fe18ab61b376550c` |
| Python Bridge Sidecar | `kryth-bridge-x86_64-pc-windows-msvc.exe` | `86,260,916` | `d8b018752df7e3a0781222c7aee8684161825622f55db2a1fe08b47e35d1c8c2` |

- Authoritative Phase 6 machine manifest: `artifacts/phase-6/rc/release-manifest.json`
- Authoritative Phase 6 checksums: `artifacts/phase-6/rc/SHA256SUMS.txt`

---

## 3. Historical Phase 4 Backup Preservation

Historical Phase 4 binaries remain preserved untouched in `artifacts/phase-4/release-backup/` and `artifacts/phase-4/release-manifest.json`:
- `KRYTH_0.1.0_x64-setup.exe`: `96,274,522` bytes (`b2b42e7f2d092ef531f3627b6d08e8c9e83970f7adc63ee4d019bd51fcafe2aa`)
- `kryth-desktop.exe`: `18,509,312` bytes (`749eeaf73e7169358f308d8938234434e060e33b3053fdcfec058ccc55358986`)

---

## 4. Documented vs. Actual Repository Discrepancies Identified at Phase 7 Entry

1. **Root `SHA256SUMS.txt` & `docs/release/release-manifest.md` / `release-notes-v0.1.0.md`:** Still referenced historical Phase 4 hashes (`b2b42e7f...`) instead of the Phase 6 certified RC hashes (`1ea0876d...`).
2. **`pyproject.toml` description:** Line 8 stated `"An open-source desktop AI coding agent."` despite `license = { file = "LICENSE" }` (`Proprietary` / All Rights Reserved).
3. **`README.md`:** Did not yet reflect the Phase 6 positioning, complete screenshot set, Known Limitations (e.g., no mid-turn general Agent Pause/Resume, unsigned Windows binary, `bsk` external extension scope), or `v0.1.0` Release Downloads section.
4. **Remote `v0.1.0` tag:** `origin` `refs/tags/v0.1.0` points to older commit `470aecd3855bdb413d95e4ea87d4139a2c490d22` and has not been updated to the Phase 6 source commit.
