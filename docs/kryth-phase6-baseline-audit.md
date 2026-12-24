# KRYTH Phase 6 — Baseline & Release Protection Audit

**Date:** 2026-12-24  
**Branch:** `main`  
**Current HEAD Commit:** `66cb2a8` (`release: KRYTH v0.1.0 desktop hardening, startup optimization, and public release docs`)  
**Previous Phase 4 Certified Commit:** `27ff62d1a47f6e76577bb225e666af82833dfad5` (`feat/kryth-unified-agent-ui`)  
**Existing Installer Version:** `0.1.0` (`KRYTH_0.1.0_x64-setup.exe`)

---

## 1. Existing Binary Hashes vs. Phase 4 Manifest

| Artifact | Path | Current Size | Current SHA-256 | Matches Phase 4 Manifest (`artifacts/phase-4/release-manifest.json`)? |
|---|---|---:|---|---|
| NSIS Installer | `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` | `96,274,522` | `b2b42e7f2d092ef531f3627b6d08e8c9e83970f7adc63ee4d019bd51fcafe2aa` | **Yes** (historical `27ff62d` build) |
| Desktop Exe | `apps/desktop/src-tauri/target/release/kryth-desktop.exe` | `18,509,312` | `749eeaf73e7169358f308d8938234434e060e33b3053fdcfec058ccc55358986` | **Yes** (historical `27ff62d` build) |
| Bridge Sidecar | `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` | `47,431,956` | `1f9158d45d3450b758b0299d4bda23d0f573718a54902f6f76ace74d569c4155` | **No** (rebuilt during Phase 6 prep via `build_bridge_fix.ps1`; Phase 4 was `86,258,472` bytes `59a543b3...` via `build_desktop_bridge.ps1`) |

> [!IMPORTANT]
> Historical Phase 4 certified `KRYTH_0.1.0_x64-setup.exe` and `kryth-desktop.exe` are preserved untouched. New Phase 6 release-candidate artifacts will be staged in `artifacts/phase-6/rc/`. Note also that `scripts/build_desktop_bridge.ps1` (with `--collect-all patchright`) must be used for the production release sidecar rather than `build_bridge_fix.ps1`.

---

## 2. Uncommitted Source Changes from 156-Prompt Evaluation

- `kryth/bridge/service.py` — `_handle_set_cwd` no longer climbs to parent `.kryth`/`.git` when an explicit folder is chosen.
- `apps/desktop/src-tauri/src/lib.rs` — `start_bridge_inner` honors explicit valid directories without climbing.
- `agent/harness/verification.py` & `agent/harness/visual_quality.py` — `horizontal-overflow` guarded behind `inner_width >= 200`.
- `tools/registry.py` & `agent/harness/loop_guard.py` — `ActionLoopGuard` tracks only failing calls; mutating success clears prior read failures.
- `agent/harness/code_analysis.py` — `find_orphaned_files` scans `.html`/`.htm`/`.css` references.
- `prompts/identity.py` & `prompts/system.py` — KRYTH identity and safe runtime context.
- `apps/desktop/src/components/ui/thinking-loader-clean.tsx` & `thinking-loader-clean.css` — extracted CSS so Vite bundles it cleanly.
- Regression tests added: `tests/test_set_cwd_workspace.py`, `tests/test_dom_audit_viewport.py`, `tests/test_loop_guard.py`, `tests/test_orphaned_file_html_ref.py`, `tests/test_identity_prompt.py`, `tests/tool_certification/`.

---

## 3. Outstanding Gaps Entering Phase 6

1. **Diff Panel Initial Selection:** When multiple files are modified, the right-hand diff panel initially selects an empty `artifact.md` tab instead of the first modified source file.
2. **Browser Wrapper Certification:** `browser_setup`, `browser_autonomous_task`, and `browser_execute_plan` require individual positive, negative, cancellation, timeout, and workflow certification.
3. **Pause/Resume Product Decision:** Verify whether mid-turn Pause/Resume is architecturally supported or document Stop + Session Resume accurately.
4. **Release Build, Clean Installer Validation, & Packaged CUA Certification:** Build production release artifacts, test fresh/spaces/upgrade/uninstall NSIS flows, and run CUA workflows against the installed release binary.
