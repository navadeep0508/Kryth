# KRYTH Technical Debt

**Audit date:** 2026-11-26  
**Scope:** Pre-desktop technical debt review

---

## Priority: High

| ID | Issue | Location | Impact |
|---|---|---|---|
| TD-001 | 15 modified core files uncommitted | repo root | No rollback point; risk of branch drift |
| TD-002 | Bridge/TUI/browser code entirely untracked | kryth/bridge, tui/, tools/browser/ | Cannot be restored if accidentally deleted |
| TD-003 | No initial commit on feature/desktop branch | git | Audit baseline unclear |

**Recommendation:** Commit all current changes immediately as `chore: phase 2/3 bridge and browser integration` before beginning desktop work.

---

## Priority: Medium

| ID | Issue | Location | Impact |
|---|---|---|---|
| TD-004 | Windows asyncio pipe-close teardown warning | tests/ | Noise; masks real failures in CI |
| TD-005 | `main.py` has no `--gui-launch` passthrough to bridge | main.py | Desktop must call bridge directly for now |
| TD-006 | Bridge `events.py` referenced in context summary but doesn't exist as separate file | kryth/bridge/ | Protocol docs may be incomplete |
| TD-007 | Discovery file uses `%LOCALAPPDATA%` path — not tested on clean Windows install | kryth/bridge/server.py | May fail if `LOCALAPPDATA` is unset |

---

## Priority: Low / Info

| ID | Issue | Location | Impact |
|---|---|---|---|
| TD-008 | `kryth/bridge/protocol.py` still references "Vulcan Code" in docstring | protocol.py L4 | Branding inconsistency — rename to "KRYTH Desktop" |
| TD-009 | `server.py` imports `x-vulcan-service-token` as a fallback header | server.py L74 | Legacy artifact — remove once desktop is stable |
| TD-010 | `tools/base.py` modified but no bridge-specific extension visible | tools/base.py | Unclear what changed — needs diff review |
| TD-011 | No `AGENTS.md` at repo root | / | Agent policy not declared |
| TD-012 | No `.agents/` skills or rules | / | No agent guardrails |

---

## Debt Already Resolved

| Issue | Resolution |
|---|---|
| Vulcan/Electron desktop code | Fully removed |
| `test_describe_flag` subprocess pipe | Fixed with `stdin=DEVNULL` |
| `test_typed_diff_and_terminal_attachments_emitted` | Fixed with `echo hello-attach` |
| `test_desktop_http_rpc_shared_session_approvals` | Fixed with `write` tool |
