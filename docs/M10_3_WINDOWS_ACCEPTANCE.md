# KRYTH Desktop — M10.3 Windows Acceptance Record

Date: 2026-11-28

---

## 1. Installer Configuration Verification (Phase 4)

- **Config**: `apps/desktop/src-tauri/tauri.conf.json`
  - `bundle.windows.nsis.installMode`: `"currentUser"` (verified)
  - `bundle.externalBin`: `["binaries/kryth-bridge"]` (verified)
  - `bundle.targets`: `["nsis"]` (verified)
- **Installer artifact** (unchanged from M10.2 rebuild):
  - `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` (`48,450,886` bytes, `46.21 MiB`)
  - SHA-256: `65817b93471805eeae0225e3e22cc2b96bee53f80ad967e722a5a5bb2688bb2e`

---

## 2. Clean Windows VM Acceptance (Phase 5)

- **Status**: `BLOCKED`
- **Reason**: No clean Windows 11 VM (without Python, Node.js, Rust, `uv`, and checkout) is available in this headless terminal session. Developer workstation was not destructively overwritten.
- **Manual procedure**: `docs/M10_MANUAL_GUI_ACCEPTANCE.md`

---

## 3. Interactive WebView2 GUI Acceptance (Phase 6)

- **Status**: `UNVERIFIED`
- **Reason**: No interactive GUI mouse/keyboard automation or screenshot capture tool is available in this terminal session (`docs/evidence/m10_3/` not populated with fabricated screenshots).

---

## 4. Authenticode Signing Review (Phase 7)

- **Workflow**: `.github/workflows/desktop-windows-release.yml` includes optional protected-secret Authenticode signing (`WINDOWS_SIGNING_CERT_PFX_BASE64`, `WINDOWS_SIGNING_CERT_PASSWORD`, RFC 3161 timestamping via `http://timestamp.digicert.com`) and `.sha256` checksum generation.
- **Current artifacts**: `NotSigned` (no production signing certificate available in this environment). Remains a public-distribution blocker.
