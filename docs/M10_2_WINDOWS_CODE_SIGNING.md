# KRYTH Desktop — M10.2 Windows Code-Signing Readiness

Date: 2026-11-28

---

## 1. Current Signature Status

All current release artifacts (`kryth-desktop.exe`, `kryth-bridge-x86_64-pc-windows-msvc.exe`, `KRYTH_0.1.0_x64-setup.exe`) are **`NotSigned`** (`Get-AuthenticodeSignature`).

---

## 2. Build Categories

- **Unsigned development / internal test build**: Current local and CI builds without signing secrets. Windows SmartScreen displays an "Unknown publisher" warning on clean machines.
- **Signed internal test build**: Signed with an organization internal CA certificate (trusted only on enrolled machines).
- **Signed public distribution build**: Signed with a publicly trusted EV/OV Authenticode certificate (e.g., DigiCert, Sectigo, or Azure Trusted Signing) plus an RFC 3161 timestamp server (`http://timestamp.digicert.com` or equivalent).

---

## 3. CI Secret Management

`.github/workflows/desktop-windows-release.yml` supports optional signing via protected GitHub Actions secrets (`WINDOWS_SIGNING_CERT_PFX_BASE64` and `WINDOWS_SIGNING_CERT_PASSWORD`), skipping signing cleanly when absent and never logging certificate contents or passwords.

---

## 4. Release Impact

No production signing certificate is available in this environment. Code signing remains an explicit **public-distribution release blocker** (internal/VM testing can proceed with unsigned builds).
