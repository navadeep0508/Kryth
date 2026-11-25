# Rule: TESTS_NEVER_REGRESS

**Priority:** CRITICAL

## Rule

The baseline is 496 Python tests passing, 1 skipped, as of 2026-11-26.

This number MUST NOT decrease at any milestone gate.

You MUST run the full test suite before marking any milestone complete:

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth
python -m pytest -q --tb=short
```

If any test fails:
1. STOP implementation work
2. Identify root cause
3. Fix the regression
4. Re-run the full suite
5. Only continue when all tests pass

## Adding New Tests

For every new Python module or significant function:
- Add a test in `tests/`
- Follow existing test patterns (pytest-asyncio for async)
- Tests must be deterministic — no random ports that may conflict

## TypeScript Tests

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth\tui
bun test
```

4 tests must pass. Add new tests for new TUI components.

## Rust Tests (once M3 starts)

```powershell
Set-Location c:\Users\navadeep\Documents\projects\kryth\apps\desktop\src-tauri
cargo test
```
