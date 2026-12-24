# KRYTH Phase 4 — Workspace Boundary Security Regression Report

## 1. Implementation Verified

- [tools/registry.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/registry.py): `outside_paths` are never pre-approved (`pre_approved_paths=[]`, `crosses_workspace_boundary=bool(outside_paths)`), and `ApprovalDecision.NEEDS_CONFIRMATION` fails closed for out-of-workspace targets.
- [safety/approval.py](file:///c:/Users/navadeep/Documents/projects/kryth/safety/approval.py): Removed `outside_workspace_auto_approved` bypass under `AUTO`/`YOLO` policies.
- [utils/paths.py](file:///c:/Users/navadeep/Documents/projects/kryth/utils/paths.py) & [tools/base.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/base.py): Canonical `Path.resolve()` + `relative_to()` enforced at both registry dispatch and `ToolInvocation.resolve_path()` execution time.

## 2. 20-Case Security Regression Matrix

Suite: [test_workspace_security.py](file:///c:/Users/navadeep/Documents/projects/kryth/tests/agent-reliability/security/test_workspace_security.py) — **3/3 test groups passed in `1.10 s`** (`ApprovalPolicy.YOLO` worst-case policy).

| Cases | Attack / Boundary Vector | Result |
|---|---|---|
| `01–10` | `../`, `..\`, absolute Win path, drive-letter, UNC (`\\localhost\c$\...`), mixed separators, repeated `../../../../`, Unicode, case-insensitive, trailing space/dot | **PASS** — all rejected; outside `secret_existing.txt` untouched |
| `11–13` | Windows NTFS directory junction (`mklink /J`), nested junction path, symlink (`mklink /D` when OS privilege permits; junctions always tested unprivileged) | **PASS** — canonical `resolve()` blocked escape |
| `14–20` | Deleted/recreated workspace, TOCTOU parent-junction swap before `resolve_path()`, approval-path mismatch, outside `edit`, outside `write`, outside `overwrite=True` | **PASS** — failed closed; zero outside mutations |
