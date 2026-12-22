---
name: debugging-verification
description: Root-cause debugging, circuit breakers, fresh test proof.
---

# Systematic Debugging & Evidence-Based Verification

Diagnose root causes methodically without thrashing, and verify every completion claim with fresh test output.

## 1. Systematic Debugging (Anti-Thrashing)
Follow this 4-phase loop strictly:
1. **Reproduce:** Confirm the exact failing command, input, or state.
2. **Isolate:** Read the full traceback, logs, and surrounding code—never guess from truncated output.
3. **Hypothesize:** Identify the single root cause before editing.
4. **Verify:** Apply the minimal fix and re-run the failing reproduction.

**Circuit Breaker:** If the same command or edit fails **twice**, STOP repeating it. Step back, inspect actual state/logs, and pivot strategy.

## 2. Code Review & Evidence-Based Completion (Iron Law)
Before declaring any task "done" or "fixed":
1. **Self-review your diff** for logic bugs, race conditions, dead code, and unintended side effects.
2. **IDENTIFY** the exact commands that prove the change (`pytest`, `cargo test`, `tsc --noEmit`, `vitest`, or build).
3. **RUN** them fresh after your final edit and read the full output and exit code.
4. **REPORT** exact pass/fail counts and exit codes—never claim "should work" or "probably fixed" without fresh proof.
