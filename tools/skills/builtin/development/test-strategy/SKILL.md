---
name: test-strategy
description: Choose and run the right tests - unit, integration, end-to-end, regression - and diagnose failures honestly.
license: KRYTH-Proprietary
metadata:
  author: KRYTH
  version: 1.0.0
  category: development
  activation-triggers: python bug; pytest fail; failing python test; traceback; pytest; asyncio error; import error; python exception
  phase: test
---

# Test Strategy & Failure Diagnosis

## Pick the layer

| Layer | Proves | Cost | Use for |
|---|---|---|---|
| Unit | one function's contract | low | parsing, classification, pure transforms |
| Integration | modules wired together | medium | tool → approval → effect, bridge command → service |
| End-to-end | the user's path | high | packaging, sidecar lifecycle, browser flows |
| Regression | a specific past bug stays fixed | low | every security/behavior fix |

Prefer the lowest layer that can actually fail for the reason you care about. A
unit test that mocks the thing under test proves nothing.

## Writing tests that mean something

- Assert behavior at the boundary: inputs, outputs, side effects, refusal paths.
- One behavior per test; the name states the behavior, not the function name.
- Use `tmp_path` and isolated config dirs; never touch the user's real data.
- Parametrize matrices (policy × mode × input) instead of duplicating bodies.
- Cover failure modes explicitly: empty, malformed, denied, timed out, cancelled.
- Tests must be deterministic: no real sleeps as synchronization, no network, no
  dependence on execution order.

## Coverage policy

Coverage is a discovery tool, not a target. Require coverage of decisions that can
lose data or security (approval gates, path checks, redaction) and of every bug you
fix. Ignore percentage vanity in glue code.

## Running

```
rtk py -3 -m pytest -q --tb=short                       # Python (baseline must not regress)
cd apps/desktop && rtk npx vitest run                   # React
cd apps/desktop/src-tauri && rtk cargo test             # Rust
```

KRYTH baseline: see `docs/DEVELOPMENT_STATUS.md` for the current counts. A drop in
passing tests is a regression even if your new tests pass.

## Diagnosing a failure

1. Read the whole traceback / assertion diff; never act on the last line alone.
2. Reproduce in isolation: run only that test, then bisect inputs.
3. Decide whether the test or the code is wrong. Do not weaken an assertion to
   make it pass — that hides the bug the test exists for.
4. Fix the cause, rerun the failing test, then the affected suite.
5. If a test is environment-flaky, prove it (run 3×, capture timings) and report
   it as flaky with evidence instead of silently skipping.

## Honest reporting

- Report exact commands, pass/fail/skip counts, and exit codes.
- Distinguish **passed**, **failed**, **could not run**.
- Never write "all tests pass" when any gate failed or was not executed.
