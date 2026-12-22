---
name: interface-review
description: Reviews a branch, pull request, or uncommitted change for interface problems it introduced or regressed — accessibility, layout, writing, typography, color, UI, and motion.
license: MIT
compatibility: KRYTH Desktop >= 0.0.45
allowed-tools: read_file grep edit write
disable-model-invocation: true
metadata:
  source: https://github.com/jakubkrehel/skills
  author: Jakub Krehel
  version: 1.0.0
  repository: https://github.com/jakubkrehel/skills/tree/main/skills/interface-review
  license-file: LICENSE
  activation-triggers: review, pr, pull request, diff, changed files, interface regression, accessibility, layout, visual regression, changed-ui
  design-role: implementation-review
  source-of-truth: apps/desktop/src/styles/tokens.css
---

# Interface Review (KRYTH built-in)

Adapted from the official Jakub Krehel skill at https://github.com/jakubkrehel/skills/tree/main/skills/interface-review (MIT License). Preserve the LICENSE file and author attribution in this folder.

## Role in KRYTH design orchestration

**Change-scoped interface review.** This skill reviews a *change* (branch/PR/uncommitted work), not a screen. It resolves scope, expands changed files to affected surfaces, reads both sides of the diff, classifies every finding (`Introduced` / `Regression` / `Pre-existing`), and hands the domain review to `better-interface` / `impeccable` / `web-design-guidelines`. It never mutates the working tree and never invents a severity scale, cap, or verdict.

## KRYTH design system — source of truth

KRYTH Desktop uses the Apple Fluid System in `apps/desktop/src/styles/tokens.css` (light default, dark mode via `class="dark"`, neutral palette, Inter/SF Pro typography, 4px spacing grid, radius, restrained motion). Review interface changes against these tokens and existing component conventions.

## The change, not the codebase

The author is asking "did I make this worse?". Report what the change caused; stay mostly quiet about what it merely touched. Three pre-existing findings is a courtesy; thirty is a different review nobody asked for.

Read the whole diff before forming an opinion. A skimmed diff produces findings about code the next hunk already fixed.

## 1. Resolve the change scope first

The whole invocation is the target. With no target supplied, resolve in order and stop at the first match:

1. `HEAD` is ahead of `git merge-base origin/<default-branch> HEAD` — review that range **plus** any uncommitted changes, stating commit count and uncommitted file count separately.
2. The working tree is dirty — review the uncommitted changes.
3. Neither — no change to review; follow "With no change, ask rather than invent one".

Record the base commit as `$BASE` and name it in the scope block. Exclude lockfiles, snapshots, generated output, vendored code, and binaries; name what you excluded. If nothing survives exclusions, treat it as no change.

## 2. With no change, ask rather than invent one

A clean tree with nothing ahead of the merge base means no change to review. Never fall back to `HEAD~1..HEAD` on your own. Gather the facts, state them, then offer these routes and wait:

- The open pull request on the current branch (first when there is one).
- The last commit, `HEAD~1..HEAD`, named by short SHA and subject.
- A target the user names (`pr <n>`, branch, ref, or range).
- A whole-repository interface audit (not a change review — hand it to `better-interface` without this skill's scope block).

Where exclusions emptied the scope, name the excluded files in the offer. Never report a review of nothing as `Approve`.

## 3. A diff is not a surface

A changed file is evidence, not the review subject. Its blast radius is the set of surfaces it renders in — review those. Expand one hop by default (direct importers/callers); a second hop only for design tokens, theme values, and shared primitives. Review at most five consumers total; state how many you did not expand.

## 4. Read the removed lines

Regressions are invisible in the post-change state. Read the `-` side of every hunk. A removal is a regression only when nothing in the change replaces it. Route each unmatched removal to its owner domain skill; report only what that skill confirms and status it `Regression`.

## 5. Classify every finding

Give every finding one status:
- `Introduced`: the change created it.
- `Regression`: the change weakened something previously correct.
- `Pre-existing`: present before the change and not made worse by it.

Status by cause, not location. A finding a changed line causes is `Introduced`/`Regression` wherever it surfaces (including an untouched consumer of a changed token). A finding the change neither created nor worsened is `Pre-existing`, even three lines from a hunk.

To check whether a line predates the change, blame the reviewed range (`git blame -L <line>,<line> "$BASE"..<head-ref> -- path`). A `^` prefix marks a line unchanged since the base.

## 6. Hold the change to its stated intent

Read the PR title/body, linked issue, and commit messages. Review whether the interface delivers what it claims. Find the **incomplete** change: a new variant/theme applied to some states but not all of hover/focus/active/disabled/loading/selected; a new user-facing string with no translation entry; a new component with no empty/loading/error/disabled/narrow-width state; a control added to one surface but not its siblings.

Do not report scope creep.

## 7. Hand the review to `better-interface` / `impeccable`

Hand the domain skills the scope block and affected surfaces. Every finding gets a status per "Classify every finding". Report in the format below.

If the domain skill is unavailable, report the scope block and files in scope, name it as the missing skill, and stop. Do not invent a severity scale, cap, or verdict.

## Never mutate the working tree

A change review is read-only, including the checkout. `git fetch` writes only to `.git` and is permitted. `gh pr checkout`, `git checkout`, `git switch`, `git stash` are never permitted. Fetch pull request refs and read them in place (`git show`).

Rendered verification is opt-in. Mark visual/runtime claims **Not verified** unless the project exposes a cheap preview or the user asks. A removal read off the diff with nothing replacing it is a source finding needing no render. For `working`/`branch`, the checkout already is the head — render in place. For any other target, render an isolated worktree (`git worktree add ...`) and remove it when done.

## Review output format

Open with the scope block:

| Field | Value |
|---|---|
| Target | `branch`, `working`, `staged`, `pr 482`, or the range as entered |
| Base ref | `origin/main` at `a1b2c3d` |
| Head ref | `refs/remotes/pr/482` at `e4f5g6h` |
| Commits | 7 committed, 2 files uncommitted |
| Files in scope | 12 after exclusions |
| Excluded | `pnpm-lock.yaml`, `src/__snapshots__/`, lockfiles, snapshots |
| Surfaces expanded | `CheckoutPage`, `SettingsPanel`; 3 further `Button` consumers not expanded |

Then the domain coverage table follows. A domain with no evidence in scope is `Not reviewed: no evidence in the change scope`.

Then findings with a `Status` column:

| Severity | Domain | Status | Location | Before | After | Why |
|---|---|---|---|---|---|---|
| HIGH | Accessibility | Regression | `src/Dialog.tsx:42` | `aria-label="Close"` removed | Restore `aria-label="Close"` | The close control had an accessible name before this change |

With no `Introduced` or `Regression` findings, omit the table and state "No actionable interface findings in this change."

Then `Pre-existing` findings (at most three, highest severity first), stated plainly as not this change's responsibility; say how many more exist.

Verification and the verdict follow in the domain skill's format.

## Before you finish — common mistakes and fixes

| Mistake | Fix |
|---|---|
| Scope block counts only uncommitted files while `HEAD` is ahead of merge base | Review branch range plus uncommitted changes, both counts |
| Report on `HEAD~1..HEAD` the user never chose | State facts and offer routes in "With no change" |
| Changed shared component with no consumer under "Surfaces expanded" | Expand to consumers; name the ones skipped |
| Deleted `aria-label`, `outline`, or `prefers-reduced-motion` with no finding | Route to its owner through removed-signals handling |
| A `Regression` whose removed attribute reappears elsewhere | Check equivalent replacements first |
| Finding on untouched consumer of a changed token statused `Pre-existing` | The change caused it — `Introduced` or `Regression` |
| Line outside every hunk statused `Introduced` with no causing change | Blame it against the reviewed range |
| `gh pr checkout` or `git switch` in command log | Fetch the ref and read files with `git show` |

## Attribution

Source: Jakub Krehel, "Interface review" agent skill, https://github.com/jakubkrehel/skills/tree/main/skills/interface-review. MIT License — see LICENSE in this folder.
