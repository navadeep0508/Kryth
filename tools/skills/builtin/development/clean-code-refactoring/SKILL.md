---
name: clean-code-refactoring
description: Restructure existing code without changing behavior, in small verified steps.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: refactor; clean up; simplify; split module; technical debt; duplication
  phase: implement
---

# Refactoring Without Regressions

Refactoring means the observable behavior is identical before and after. If the
behavior changes, that is a feature — do it as a separate step with its own test.

## Preconditions

1. The behavior you must preserve is covered by a test. If it is not, write a
   characterization test first (assert what the code does today, even if ugly).
2. You can run that test and see it pass **before** touching the source.
3. You know your diff budget. Refactors that sprawl mix concerns and become
   unreviewable.

## Safe sequence

1. **Seam first** — introduce the boundary (function, module, interface) while
   keeping call sites unchanged.
2. **Move, don't rewrite** — relocate code verbatim, then simplify in a separate
   edit so a failure has one candidate cause.
3. **Delete last** — remove the old path only when no call site remains and a
   search proves it.

After each step: run the covering test. A red test means revert that step, not
patch over it.

## What "clean" means here

- One reason to change per unit; names describe behavior, not implementation.
- Explicit data shapes at boundaries; no `dict[str, Any]` where a typed model exists.
- Errors carry the action that failed and the value that caused it.
- No dead branches, no commented-out code, no flags that are always true.
- Duplication removed where the copies must change together; kept where they are
  genuinely independent.

## Complexity reduction

- Replace nested conditionals with early returns.
- Extract the happy path; push error handling to the edges.
- Collapse pass-through layers: a module that only forwards calls to another
  module is a seam you did not need.
- Long functions usually hide two responsibilities; split on the data they touch.

## Stop conditions

Stop refactoring when the requested change is done and verified. Additional
polish is a new request; unrequested rewrites destroy reviewability and can
silently change behavior.

## Verification

```
rtk py -3 -m pytest tests/<area> -q
rtk npm run type-check     # apps/desktop
rtk cargo clippy -- -D warnings  # apps/desktop/src-tauri
```

Report the exact commands and exit codes. "Should still pass" is not evidence.
