# KRYTH Phase 7 — Security, Licensing & Repository Hygiene Report

**Audit Date:** 2026-12-24  
**Scope:** Tracked/staged repository files, `LICENSE`, `pyproject.toml`, `.gitignore`, and local scratch directories.

---

## 1. License Audit

- **Root `LICENSE`:** Present (`Copyright © 2026 Navadeep Pullagura. All Rights Reserved.`), proprietary all-rights-reserved notice stating public visibility grants no copying, modification, or distribution rights.
- **`README.md` License Section:** Matches `LICENSE` and explicitly separates third-party dependencies (`THIRD_PARTY_LICENSES.md`, `LICENSE-OPENWORK`, `LICENSE-AIONUI`).
- **`pyproject.toml`:** `license = { file = "LICENSE" }` and `License :: Other/Proprietary License`. Updated `description` from `"An open-source desktop AI coding agent."` to `"A proprietary Windows desktop AI agent for coding, browser automation, and terminal workflows."` to eliminate the description/license contradiction.
- **Note on Full EULA:** The root `LICENSE` is a clear proprietary copyright & non-grant notice; if commercial distribution later requires warranty disclaimers, governing law, or arbitration clauses, a dedicated EULA should be reviewed by counsel.

---

## 2. Secret & Credential Scan

Scanned all tracked files (`git ls-files`) for `nvapi-`, `sk-`, `ghp_`, `github_pat_`, `AKIA`, and `BEGIN ... PRIVATE KEY`:
- **Result:** `SecretHits=0` (zero real credentials or private keys in tracked files).
- **Credential Handling:** `BridgeInfo` and `startup.log` never expose `serviceToken` or provider API keys; keys are stored in Windows Credential Manager (`keyring`) with ACL-hardened TOML fallback.

---

## 3. `.gitignore` Audit

Verified `.gitignore` excludes:
- `.env`, `.venv`, `env/`, `venv/`
- `node_modules/`, `apps/desktop/dist/`, `apps/desktop/src-tauri/target/`, `tui/dist/`, `release/`
- `*.db`, `bridge.discovery.json`, `bridge.lock`, `.kryth/`, `.kryth_worktrees/`, `shadow_git/`, `*.log`

Note: `artifacts/` is **not** globally ignored; binary deliverables (`artifacts/phase-4/release-backup/`, `artifacts/phase-6/rc/*.exe`) should remain untracked (distributed via GitHub Releases rather than committed into git history).

---

## 4. Local Scratch Directories Classification (Not Deleted)

Inspected without modifying or deleting:

| Directory | Items | Gitignored | Classification | Recommendation |
|---|---:|---|---|---|
| `CUsersnavadeepDocumentsprojectskryth.kryth-capability-test` | `0` | `False` | **Safe to remove** (empty malformed-path artifact from earlier Windows path bug) | Remove with user confirmation before committing |
| `brag-output/` | `39` | `False` | **Requires user confirmation** | Media/launch video outputs; keep outside git or delete if no longer needed |
| `browser-poc/` | `1` | `False` | **Safe to remove** (or archive outside repo) | Scratch PoC directory; do not commit |
| `browser-qa/` | `5` | `False` | **Safe to remove** (or archive outside repo) | Scratch QA directory; do not commit |
| `kryth-local-test-site/` | `2` | `False` | **Safe to remove** (or archive outside repo) | Local test HTML fixture; do not commit |

*(Also note `m KRYTH-BROWSER` dirty submodule state should be reviewed by the maintainer before committing.)*
