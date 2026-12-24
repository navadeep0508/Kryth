# KRYTH Phase 7 — Artifact Integrity & PE Metadata Report

**Audit Date:** 2026-12-24  
**Inspected Directory:** `artifacts/phase-6/rc/`

---

## 1. Checksum & Size Verification

All files in `artifacts/phase-6/rc/` were re-hashed using PowerShell `Get-FileHash -Algorithm SHA256` and verified against `artifacts/phase-6/rc/release-manifest.json` and `artifacts/phase-6/rc/SHA256SUMS.txt`:

| File | Exists | Size (bytes) | Recalculated SHA-256 | Manifest / SHA256SUMS Match |
|---|---|---:|---|---|
| `KRYTH_0.1.0_x64-setup.exe` | Yes | `96,277,977` | `1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99` | **PASS** (exact match) |
| `kryth-desktop.exe` | Yes | `18,508,288` | `25d7de08deab83bcd1d3a2f979e9c387c6a334ccbec4f528fe18ab61b376550c` | **PASS** (exact match) |
| `kryth-bridge-x86_64-pc-windows-msvc.exe` | Yes | `86,260,916` | `d8b018752df7e3a0781222c7aee8684161825622f55db2a1fe08b47e35d1c8c2` | **PASS** (exact match) |
| `release-manifest.json` | Yes | `1,073` | `fec9050ac604ed7c339d65194bfb30804daa0ef05858703db97121e91e7147bf` | Valid JSON manifest |
| `SHA256SUMS.txt` | Yes | `285` | `a72b42c77b991b50ac42a6345907304eb02dbfb3dd10aee0e4137ba0235d0afc` | Matches all 3 `.exe` hashes |

- **No historical Phase 4 substitution:** All three hashes are distinct from `artifacts/phase-4/release-backup/` and match the Phase 6 production build.
- **Release vs. Debug:** Verified built via `npm run tauri:build` (`release` profile, NSIS `x64` bundle, `18.51 MB` stripped/optimized desktop binary, `91.82 MiB` NSIS installer).

---

## 2. Windows PE Metadata & Authenticode Status

Inspected via `[System.Diagnostics.FileVersionInfo]::GetVersionInfo` and `Get-AuthenticodeSignature`:

| Binary | ProductName | ProductVersion | FileVersion | CompanyName | Authenticode |
|---|---|---|---|---|---|
| `kryth-desktop.exe` | `KRYTH` | `0.1.0` | `0.1.0` | `KRYTH` | `NotSigned` |
| `KRYTH_0.1.0_x64-setup.exe` | `KRYTH` | `0.1.0` | `0.1.0` | *(empty)* | `NotSigned` |
| `kryth-bridge-x86_64-pc-windows-msvc.exe` | *(empty)* | *(empty)* | *(empty)* | *(empty)* | `NotSigned` |

### Metadata & Signing Notes
1. **Authenticode (`NotSigned`):** None of the binaries are signed with a code-signing certificate. Windows SmartScreen ("Windows protected your PC") may warn first-time downloaders; this is explicitly documented in the installation guide and release notes rather than claiming code signing.
2. **`kryth-bridge-x86_64-pc-windows-msvc.exe`:** PyInstaller onefile output does not embed a Windows `VS_VERSION_INFO` resource by default. Per Phase 7 rules, the certified binary is **not** modified post-certification.
3. **NSIS `CompanyName`:** Empty on the NSIS wrapper; `ProductName` (`KRYTH`) and `ProductVersion` (`0.1.0`) are present.

---

## 3. Acceptance Verdict

- **Artifact Integrity:** **PASS** — 100% hash/size match with Phase 6 certified RC; historical Phase 4 backups intact; binaries untouched.
