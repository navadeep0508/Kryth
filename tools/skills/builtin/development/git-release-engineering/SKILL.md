---
name: git-release-engineering
description: Branch, worktree, commit, PR and release procedure with build verification gates.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: release; package; installer; build the app; ship; version bump; signing; msi
  phase: verify
---

# Git, CI and Release Engineering

## Before you touch git

- Inspect first: `git status --short`, `git diff`, `git log --oneline -10`.
- Never reset, clean, checkout-over, or stash another person's uncommitted work.
  If the tree is dirty with changes you did not make, work around them and say so.
- Commit or push only when the user asked. A coding request is not authorization
  to publish.

## Branch and worktree workflow

1. One task per branch: `feat/<slug>`, `fix/<slug>`, `chore/<slug>`.
2. For parallel work, use a worktree (`git worktree add ../kryth-<slug> -b <branch>`)
   so a running dev server keeps its tree.
3. Rebase or merge from the base branch **before** the final verification run, so
   the green run reflects the tree that will land.

## Commit quality

- Subject: imperative, ≤72 chars, says *why* the change exists.
- Body: what changed and what was verified, with the command names.
- One logical change per commit; formatting-only churn separated from behavior.
- Never commit secrets, `.env` files, tokens, build output, or `*.tmpc` scratch copies.
- Stage files explicitly; `git add -A` in a dirty tree stages other people's work.

## Pull request preparation

- Description: problem, approach, risk, and the exact test commands plus results.
- Link the issue; list behavior changes the reviewer must know about.
- Include a "not tested / limitations" section whenever something was not exercised.
- Self-review the full diff before requesting review; fix the obvious nits yourself.

## CI expectations

A landing change keeps every gate green:

```
rtk py -3 -m pytest -q --tb=short     # Python
rtk py -3 -m ruff check .             # lint
cd apps/desktop && rtk npm run type-check && rtk npx vitest run
cd apps/desktop/src-tauri && rtk cargo fmt -- --check && rtk cargo clippy --all-targets -- -D warnings && rtk cargo test
```

A flaky gate is a bug: fix it or quarantine it with an owner and a ticket. Do not
disable a gate to land a change.

## Release preparation

1. Version bump consistent across `pyproject.toml`, `package.json`, `Cargo.toml`,
   `tauri.conf.json`; the sidecar version must match what the shell expects.
2. Regenerate generated artifacts (protocol types, schema) and confirm no diff.
3. Build the installer, then test it on a clean profile: no dev Python, no
   dev environment variables, signing verified.
4. Record evidence: build command, artifact path, checksum, install result, and
   the smoke test list that ran.
5. Never announce a release from a build you did not install and launch.

## Rollback

Know the rollback before shipping: previous artifact/version, how to unpublish,
and how to migrate data backward (or why it is not needed).
