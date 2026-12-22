---
name: code-review
description: Review a diff for correctness, regressions, maintainability and missing tests, with file:line evidence.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: build; implement; add feature; new feature; create; add support; scaffold; react
  phase: review
---

# Code Review

Review the change, not the author. Findings must be actionable and evidenced.

## Order of attention

1. **Correctness** — does it do what it claims for edge cases, empty inputs,
   failures, cancellation, and concurrent use?
2. **Regressions** — what existing behavior could this break? Search call sites.
3. **Scope** — is anything changed that the request did not ask for?
4. **Security** — hand off to `security-review` for anything touching paths,
   shell, credentials, auth or untrusted input.
5. **Clarity and maintainability** — could a new maintainer change this safely?
6. **Tests** — does a test actually fail without the change?

## Checklist

- Errors carry context; no swallowed exceptions, no bare `except Exception: pass`.
- No dead code, debug prints, commented-out blocks, or `TODO`s added without an owner.
- No new dependency, global, or singleton unless required and explained.
- Types are precise at boundaries; no `Any`/`any` escapes without justification.
- Resources are closed: files, subprocesses, tasks, listeners.
- Naming matches the domain (`workspace`, `sidecar`, `turn`), not the call site.
- Generated files are regenerated, not hand-edited.
- Docs/status that the change invalidated are updated.

## Output format

For each finding:

```
[severity] path:line — what is wrong
Impact: <what breaks or is exposed>
Fix: <smallest change that resolves it>
```

- Severity: `blocker` (incorrect/insecure/incomplete), `major` (real bug risk or
  maintainability debt that will bite), `minor` (clarity), `nit` (optional).
- Group by file; finish with a one-paragraph verdict and the checks you ran.

## Rules

- Do not rewrite the diff in the review; point at the fix.
- Praise is optional, specificity is not: "this is wrong" without a line is noise.
- Distinguish **verified** (you ran it), **inspected** (you read it), and
  **unverified** (you could not check). Never blur these.
- If tests were not run, the review must say so plainly.
