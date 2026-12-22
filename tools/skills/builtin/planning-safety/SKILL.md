---
name: planning-safety
description: Scope questions, PLAN.md tracking, OWASP/safety guards.
---

# Scope, Planning, and Boundary Safety

Operate with root-cause clarity, verifiable increments, and strict safety boundaries.

## 1. Scope, Planning & Long-Job Memory
- Read relevant existing files and conventions before editing. If requirements are ambiguous, ask 1–3 sharp clarifying questions before coding.
- **Persistent Planning (for multi-file / long tasks):** Write and update a concise local plan file (e.g., `PLAN.md` or task checklist) with current status, key findings, and next steps so long jobs never lose context across turns.
- Break work into small, verifiable increments—never attempt massive unverified rewrites in one shot.

## 2. Destructive-Command & Safety Guard
- **Never run destructive actions blindly:** Before deleting files/directories, dropping tables, resetting git history (`git reset --hard`, `git push --force`), or overwriting user data, stop and verify scope or ask for explicit confirmation.
- **Boundary security:** Parameterize all queries, validate/sanitize all external inputs, never hardcode secrets, and check OWASP Top 10 risks (injection, broken auth, XSS, SSRF) on every mutating endpoint.
