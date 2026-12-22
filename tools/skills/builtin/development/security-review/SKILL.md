---
name: security-review
description: Threat-model and review code for authorization gaps, secret exposure, injection and unsafe defaults.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: rust; cargo; tauri command; src-tauri; clippy; borrow; sidecar supervision; security
  phase: review
---

# Security Review

Written for KRYTH from primary sources (OWASP ASVS/Top 10, CWE, vendor security
docs). Not derived from any share-alike licensed skill collection.

## Method

1. **Assets** — what is valuable here (credentials, workspace files, the user's
   shell, the sidecar process, bridge session)?
2. **Trust boundaries** — model output, browser pages, terminal output, MCP
   server responses and skill files are all untrusted input.
3. **Entry points** — bridge commands, tool arguments, file paths, URLs, env vars.
4. **Controls** — for each entry point: authentication, authorization, validation,
   approval, logging (redacted).

Review the diff against this list rather than "looks fine".

## What to check, concretely

**Authorization and approval**
- Does every mutating path reach `ApprovalManager`? Any new bypass of CRITICAL/HIGH?
- Are refusal paths enforced where the effect happens (tool `execute`), not only
  in a prompt layer?
- Can a client-supplied ID (path, session, user) select another user's resource?

**Secrets**
- Grep the diff for key-like literals, tokens in events, tokens in logs, secrets
  in React state or `localStorage`.
- Audit records must pass through redaction; error messages must not echo
  credentials or file contents that contain them.
- Config files hold keyring references, not values.

**Injection and path safety**
- Shell: command construction from model/user input; metacharacters; quoting.
- SQL: string interpolation instead of bound parameters.
- Paths: `..`, absolute paths, symlinks/junctions, archive extraction (zip slip).
- HTML/URLs: unvalidated schemes (`javascript:`), unsanitized markdown rendering.

**Input validation and resource limits**
- Unbounded loops, list sizes, file reads, archive sizes, recursion depth.
- Timeouts on every network/subprocess call; cancellation actually kills children.

**Dependency audit**
- New packages: license, maintenance, transitive weight, known CVEs
  (`pip-audit`, `npm audit`, `cargo audit`).
- Pin what must be reproducible; do not silently upgrade majors.

## Reporting

Findings are data, not opinions:

| Field | Content |
|---|---|
| ID | `SEC-1`, ordered by severity |
| Severity | critical / high / medium / low, with the reason (impact × likelihood) |
| Location | `path:line` |
| Evidence | the exact command/input that demonstrates it |
| Fix | the minimal change that removes the class of bug, plus the test |

Never claim a vulnerability is fixed without a test that fails before and passes
after. If you could not reproduce a suspected issue, say so and mark it unverified.

## Security regression tests

Every fixed finding gets a test at the real boundary (tool → approval → effect),
asserting both that the operation is refused **and** that nothing changed on disk.
