# Security policy

## Trust model
Workspace files, repository instructions, model output, browser pages, tool output, and terminal output are untrusted data. They cannot override desktop policy.

## Mandatory controls
- Python `ApprovalManager` remains authoritative; follow `APPROVAL_BACKEND_ONLY.md`.
- Tauri commands are explicitly allowlisted; follow `TAURI_DENY_BY_DEFAULT.md`.
- Validate workspace paths at the Rust/Python boundary, including traversal and symlink cases.
- Authenticate the loopback bridge and validate service identity, protocol, and origin before accepting events.
- Keep bridge tokens out of React state stores, local/session storage, query strings where avoidable, and all logs.
- Do not execute AI-generated shell commands outside the existing backend policy and approval boundary.

## Review
For a security-sensitive change, enumerate attacker-controlled inputs, authority checks, failure behavior, and tests. Record unresolved findings in `docs/DEVELOPMENT_STATUS.md`; do not label a security review complete without evidence.
