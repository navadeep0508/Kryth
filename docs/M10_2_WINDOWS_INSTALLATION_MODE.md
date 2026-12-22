# KRYTH Desktop — M10.2 Windows Installation Mode Decision

Date: 2026-11-28

---

## Comparison: `currentUser` vs `perMachine`

| Criterion | `currentUser` | `perMachine` |
|---|---|---|
| Administrator / UAC | **Not required** (standard user can install) | Requires Administrator UAC prompt |
| Install location | `%LOCALAPPDATA%\Programs\KRYTH\` | `%ProgramFiles%\KRYTH\` |
| Shortcuts | Per-user Start Menu / Desktop | All-users Start Menu / Desktop |
| User data & discovery | `%LOCALAPPDATA%\com.kryth.desktop\` & `%LOCALAPPDATA%\kryth\` (per-user) | Same per-user directories |
| Upgrade & uninstall | Standard user can upgrade/uninstall | Requires Administrator UAC |

---

## Decision

**Selected mode:** `currentUser`

**Reasoning:**
- KRYTH Desktop stores all runtime state (`bridge.discovery.json`, `bridge.lock`, `EBWebView`), configuration, and session history per-user under `%LOCALAPPDATA%` / `%APPDATA%`.
- `currentUser` eliminates unnecessary Administrator elevation prompts during installation, upgrades, and uninstallation for individual developers.
- Updated `apps/desktop/src-tauri/tauri.conf.json` (`bundle.windows.nsis.installMode: "currentUser"`) and regenerated `KRYTH_0.1.0_x64-setup.exe`.
