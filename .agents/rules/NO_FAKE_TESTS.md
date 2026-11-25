# Rule: NO_FAKE_TESTS

**Priority:** CRITICAL

## Rule

Never claim a test PASSED without actually executing it.

If you cannot execute a test due to environment limitations, mark it **BLOCKED** and explain why.

If a test fails, fix the actual bug — never modify the test to make it pass unless the test itself is incorrect.

If you add new code, you MUST add tests for it.

## Verification Protocol

For every milestone gate:
1. Run `python -m pytest -q --tb=short` and record the last 5 lines.
2. Run `cd tui && bun test` and record the result.
3. Run `cargo test` in `apps/desktop/src-tauri/` once it exists.
4. All 496 Python tests must pass. Zero regressions accepted.
