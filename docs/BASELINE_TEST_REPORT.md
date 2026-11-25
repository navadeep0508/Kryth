# KRYTH Baseline Test Report

**Date:** 2026-11-26  
**Branch:** feature/desktop  
**Engineer:** Automated audit

---

## Python Test Suite

```
Platform:     Windows / Python 3.14.5
Command:      python -m pytest -q --tb=short
Duration:     31.33 seconds
Result:       496 passed, 1 skipped, 2 warnings
Exit code:    0 (SUCCESS)
```

### Warnings

```
ValueError: I/O operation on closed pipe
asyncio/windows_utils.py line 109
```

This is a known Windows/Python 3.14 asyncio teardown warning when a subprocess pipe is closed before the event loop fully drains. It is non-fatal and pre-existing in the repository. Does not indicate a bug.

### Skipped Tests

1 test skipped — platform-conditional (non-Windows path in browser detection). Expected on Windows.

---

## TypeScript / OpenTUI

```
Command:      npx tsc --noEmit (tui/)
Result:       CLEAN (0 errors)

Command:      bun test (tui/)
Result:       4 passed, 0 failed
```

---

## Coverage Summary

| Component | Tests | Status |
|---|---|---|
| Agent loop | ✓ | PASS |
| Session lifecycle | ✓ | PASS |
| Config loading | ✓ | PASS |
| Approval manager | ✓ | PASS |
| Tool registry | ✓ | PASS |
| Edit/Write/Read tools | ✓ | PASS |
| Bash tool | ✓ | PASS |
| Bridge HTTP transport | ✓ | PASS |
| Bridge WS transport | ✓ | PASS |
| Bridge protocol | ✓ | PASS |
| Phase 2 reliability | ✓ | PASS |
| Phase 3 desktop compat | ✓ | PASS |
| Browser tools | ✓ | PASS |
| OpenTUI components | ✓ | PASS (bun) |

---

## Gate: Audit Passed

This baseline is accepted as the starting point for desktop development.  
No regression is acceptable — all 496 tests must continue to pass throughout development.
