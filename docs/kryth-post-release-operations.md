# KRYTH Post-Release Operations Guide

This document defines the lightweight maintenance, triage, regression, and release process for KRYTH after public `v0.1.0` publication.

---

## 1. User Support & Intake Channels

- **Bug Reports:** [GitHub Issues](https://github.com/navadeep0508/Kryth/issues/new?template=bug_report.yml)
- **Feature Requests:** [GitHub Issues](https://github.com/navadeep0508/Kryth/issues/new?template=feature_request.yml)
- **Installation & Usage Questions:** GitHub Issues / Discussions (refer users first to [Installation Guide](getting-started/installation.md) and [Troubleshooting](getting-started/troubleshooting.md)).

### Required Bug Report Information
Every actionable bug report should include:
1. KRYTH version (e.g. `0.1.0`) and installer hash if relevant.
2. Windows version & architecture (e.g. Windows 11 24H2 x64).
3. Hardware/environment context when relevant (RAM, WebView2 version, provider/model).
4. Exact reproduction steps.
5. Expected vs. actual behavior.
6. Sanitized logs from `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log` (**never** include API keys, `serviceToken`, or private workspace files).

---

## 2. Severity Classification

| Severity | Definition | Handling Target |
|---|---|---|
| **P0** | Security boundary bypass, credential exposure, silent data loss, or application-wide launch failure | Immediate triage; block further promotion; prepare hotfix patch |
| **P1** | Major core workflow broken (agent loop stuck, bridge fails to connect, installer/upgrade broken) | High-priority fix in next patch release |
| **P2** | Significant feature degradation with a documented workaround | Scheduled for upcoming patch or minor release |
| **P3** | Minor functional or UI/UX bug | Batched into regular maintenance |
| **P4** | Cosmetic polish, copy refinement, or enhancement request | Backlog / minor release planning |

---

## 3. Confirmed Defect Regression Process

Every confirmed defect must follow this 6-step workflow before release:
1. **Reproduce:** Confirm reliably on a clean or isolated workspace/install.
2. **Root-Cause Analysis:** Identify the exact code path (Rust, React, or Python bridge).
3. **Minimal Fix:** Apply the smallest scoped fix without rewriting unrelated subsystems.
4. **Regression Test:** Add an automated test (`pytest`, `vitest`, or `cargo test --lib`) that fails without the fix and passes with it.
5. **Packaged Verification:** For desktop/bridge/installer changes, rebuild and verify the packaged NSIS/executable behavior (via `cua-driver` when UI/WebView2 is affected).
6. **Release Note Entry:** Document the fix and any SHA-256 updates in `CHANGELOG.md` and release notes.

---

## 4. Release Lifecycle (Semantic Versioning)

- **Patch Releases (`0.1.1`, `0.1.2`, ...):** Targeted bug fixes, security patches, and dependency/packaging fixes with no breaking protocol changes.
- **Minor Releases (`0.2.0`, ...):** New backwards-compatible capabilities (e.g., new tools, UX improvements, or new platform targets).
- **Major Releases (`1.0.0`, ...):** Long-term stability milestone or breaking protocol/architecture changes.

*(No fixed release dates are promised; releases ship when quality gates and packaged verification pass.)*
